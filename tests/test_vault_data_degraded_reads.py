"""An optional read of `fetch_vault_data` that the node rejects or does not
answer is named in ``failed_reads``; it neither ends the read nor passes for an
absent value. A required read still ends it.

The chain is the golden vault of ``test_vault_info_fetched_golden`` plus a
Morpho and an Aave V3 market, so that every position read is reached.
"""

from __future__ import annotations

from collections.abc import Sequence
from unittest.mock import patch

import pytest
import requests
from _fake_rpc import FakeRpc
from click.testing import CliRunner
from eth_abi import encode
from eth_utils import function_signature_to_4byte_selector, keccak
from test_vault_info_fetched_golden import (
    ASSET,
    BLOCK,
    CHAIN,
    FEE_ACCOUNT,
    STORAGE,
    TIMESTAMP,
    VAULT,
    Answer,
    _addr,
    _address,
    _word,
)

from ipor_fusion import (
    IporFusionMarkets,
    NullCache,
    Web3Context,
    build_vault_info_json,
    fetch_vault_data,
)
from ipor_fusion.cli import config_store
from ipor_fusion.cli.config_store import FusionConfig, save_config
from ipor_fusion.cli.main import cli
from ipor_fusion.core import logs, rpc_codec
from ipor_fusion.core.plasma_vault import _TOTAL_ASSETS_IN_ALL_MARKETS_SLOT
from ipor_fusion.errors import ContractRevertError, RpcError
from ipor_fusion.mcp.models import VaultInfoResponse
from ipor_fusion.readers.aave_v3 import _RESERVE_DATA_TYPES
from ipor_fusion.types import ChainId, MarketId
from ipor_fusion.validation import validate_vault_state

_BALANCE_FUSES_SLOT = 0x150144DD6AF711BAC4392499881EC6649090601BD196A5ECE5174C1400B1F700
_WITHDRAW_MANAGER_SLOT = (
    0x465D2FF0062318FE6F4C7E9AC78CFCD70BC86A1D992722875EF83A9770513100
)

MORPHO_FUSE = _addr("ba14")
AAVE_FUSE = _addr("ba01")
AAVE_PROVIDER = _addr("aa01")
AAVE_POOL = _addr("aa02")
MORPHO_MARKET_ID = "0x" + "0c" * 32
_MARKETS = [
    IporFusionMarkets.ERC4626_0001,
    IporFusionMarkets.MORPHO,
    IporFusionMarkets.AAVE_V3,
]
_FUSES = {
    IporFusionMarkets.MORPHO: MORPHO_FUSE,
    IporFusionMarkets.AAVE_V3: AAVE_FUSE,
}
_SUBSTRATES = {
    IporFusionMarkets.ERC4626_0001: [_word(_addr("4626"))],
    IporFusionMarkets.MORPHO: [bytes.fromhex(MORPHO_MARKET_ID[2:])],
    IporFusionMarkets.AAVE_V3: [_word(ASSET)],
}


def _selector(signature: str) -> bytes:
    return function_signature_to_4byte_selector(signature)


_ANSWERS: dict[tuple[str, bytes], Answer] = {
    (to, _selector(signature)): answer
    for (to, signature), answer in {
        **CHAIN,
        (VAULT, "getActiveMarketsInBalanceFuses()"): encode(["uint256[]"], [_MARKETS]),
        (VAULT, "getMarketSubstrates(uint256)"): lambda args: encode(
            ["bytes32[]"], [_SUBSTRATES.get(MarketId(int.from_bytes(args)), [])]
        ),
        (AAVE_FUSE, "AAVE_V3_POOL_ADDRESSES_PROVIDER()"): _address(AAVE_PROVIDER),
        (AAVE_PROVIDER, "getPool()"): _address(AAVE_POOL),
    }.items()
}


def _handler(to: str, data: bytes) -> bytes:
    if data[:4] == _selector("getReserveData(address)"):
        return bytes(32 * len(_RESERVE_DATA_TYPES))
    if data[:4] in (
        _selector("position(bytes32,address)"),
        _selector("market(bytes32)"),
        _selector("idToMarketParams(bytes32)"),
    ):
        return bytes(32 * 6)
    answer = _ANSWERS.get((to, data[:4]))
    if answer is None:
        raise ContractRevertError("not implemented")
    return answer(data[4:]) if callable(answer) else answer


def _storage(*, withdraw_manager_slot: bool) -> dict[tuple[str, int], bytes]:
    storage: dict[tuple[str, int], bytes] = {
        (str(address), slot): value for (address, slot), value in STORAGE.items()
    }
    for market, fuse in _FUSES.items():
        slot = keccak(encode(["uint256", "uint256"], [market, _BALANCE_FUSES_SLOT]))
        storage[(VAULT, int.from_bytes(slot))] = _word(fuse)
    if not withdraw_manager_slot:
        del storage[(VAULT, _WITHDRAW_MANAGER_SLOT)]
    return storage


_KINDS = ("rpc_error", "timeout", "connection_error", "http_error")


def _fail(kind: str) -> Exception:
    """The exception the RPC client raises for a failure of ``kind``."""
    if kind == "rpc_error":
        return RpcError("rate limited")
    return {
        "timeout": requests.Timeout,
        "connection_error": requests.ConnectionError,
        "http_error": requests.HTTPError,
    }[kind]("no answer")


class _FailingRpc(FakeRpc):
    """The fake chain with one read failing: an ``eth_call`` carrying
    ``selector`` (inside a Multicall3 batch too) or addressed ``to`` it, the
    ``eth_getStorageAt`` of ``slot``, or every request of ``method``."""

    def __init__(
        self,
        kind: str,
        *,
        selector: str | None = None,
        to: str | None = None,
        slot: int | None = None,
        method: str | None = None,
        withdraw_manager_slot: bool = True,
    ) -> None:
        super().__init__(
            chain_id=1,
            block=BLOCK,
            timestamp=TIMESTAMP,
            handler=_handler,
            storage=_storage(withdraw_manager_slot=withdraw_manager_slot),
        )
        self._kind = kind
        self._selector = None if selector is None else _selector(selector)
        self._to = to
        self._slot = slot
        self._method = method

    def _fails(self, method: str, params: Sequence[object]) -> bool:
        if method == self._method:
            return True
        if method == "eth_getStorageAt":
            return int(str(params[1]), 16) == self._slot
        if method != "eth_call":
            return False
        tx = params[0]
        assert isinstance(tx, dict)
        data = bytes.fromhex(str(tx.get("data") or tx.get("input"))[2:])
        return tx["to"] == self._to or (
            self._selector is not None and self._selector in data
        )

    def request(self, method: str, params: Sequence[object]) -> object:
        if not self._fails(method, params):
            return super().request(method, params)
        if self._kind == "rpc_error":
            error = {"code": -32005, "message": "rate limited", "data": None}
            answer = {"jsonrpc": "2.0", "id": 1, "error": error}
            return rpc_codec.unwrap(answer, 1, executes=method == "eth_call")
        raise _fail(self._kind)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """A config of its own, no cache, no waiting between scan retries."""
    monkeypatch.setattr(config_store, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config_store, "CONFIG_FILE", tmp_path / "config" / "c.json")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(logs.time, "sleep", lambda _seconds: None)
    save_config(FusionConfig(providers={"1": "https://rpc.invalid"}))


def _ctx(rpc: FakeRpc) -> Web3Context:
    return Web3Context(rpc, ChainId(1), cache=NullCache())


_OPTIONAL_READS = {
    "withdraw_manager_scan": (
        {"method": "eth_getLogs", "withdraw_manager_slot": False},
        "withdraw_manager",
    ),
    "withdraw_manager_slot": (
        {"slot": _WITHDRAW_MANAGER_SLOT},
        "withdraw_manager",
    ),
    "morpho_positions": (
        {"selector": "position(bytes32,address)"},
        f"unpriceable_priced_tokens: Morpho position in market {MORPHO_MARKET_ID}",
    ),
    "aave_positions": (
        {"selector": "getReserveData(address)"},
        f"aave_positions: market {IporFusionMarkets.AAVE_V3}",
    ),
    "unpriceable_priced_tokens": (
        {"selector": "getSourceOfAssetPrice(address)"},
        "unpriceable_priced_tokens",
    ),
    "stored_markets_total": (
        {"slot": _TOTAL_ASSETS_IN_ALL_MARKETS_SLOT},
        "stored_markets_total",
    ),
    "fee_manager": ({"to": FEE_ACCOUNT}, "fee_manager"),
}


@pytest.mark.parametrize("kind", _KINDS)
@pytest.mark.parametrize("read", _OPTIONAL_READS)
def test_a_failed_optional_read_is_named_and_the_read_goes_on(read, kind):
    failure, name = _OPTIONAL_READS[read]

    data = fetch_vault_data(_ctx(_FailingRpc(kind, **failure)), VAULT, block=BLOCK)

    assert name in data.failed_reads
    validation = validate_vault_state(data)
    incomplete = [f for f in validation.findings if f.check == "incomplete_read"]
    assert len(incomplete) == len(data.failed_reads)
    assert {f.severity for f in incomplete} == {"warning"}
    what, _, detail = name.partition(": ")
    label = f"{what} ({detail})" if detail else what
    named = [f for f in incomplete if f" {label} could not be read: " in f.message]
    assert len(named) == 1
    assert validation.verdict == "warning"
    VaultInfoResponse.model_validate(build_vault_info_json(data))


def test_the_healthy_chain_has_no_failed_read():
    data = fetch_vault_data(
        _ctx(FakeRpc(chain_id=1, block=BLOCK, timestamp=TIMESTAMP, handler=_handler,
                     storage=_storage(withdraw_manager_slot=True))),
        VAULT,
        block=BLOCK,
    )  # fmt: skip
    assert data.failed_reads == []


@pytest.mark.parametrize("kind", _KINDS)
def test_a_failed_lending_health_read_is_named(kind):
    ctx = _ctx(_FailingRpc(kind))
    with patch(
        "ipor_fusion.vault_data.fetch_vault_lending_health",
        autospec=True,
        side_effect=_fail(kind),
    ):
        data = fetch_vault_data(ctx, VAULT, block=BLOCK)

    assert data.failed_reads == ["lending_health"]


@pytest.mark.parametrize("kind", _KINDS)
def test_a_failed_required_read_ends_the_read(kind):
    ctx = _ctx(_FailingRpc(kind, selector="totalAssets()"))

    with pytest.raises((RpcError, requests.RequestException)):
        fetch_vault_data(ctx, VAULT, block=BLOCK)


@pytest.mark.parametrize("kind", _KINDS)
def test_an_unknown_withdraw_manager_is_not_reported_as_none(kind):
    """No rendering may state that the vault has no WithdrawManager when the
    read that would tell did not complete."""
    ctx = _ctx(_FailingRpc(kind, method="eth_getLogs", withdraw_manager_slot=False))

    with (
        patch.object(Web3Context, "from_url", return_value=ctx),
        patch("ipor_fusion.cli.vault_cmd._auto_save_vault", autospec=True),
    ):
        result = CliRunner().invoke(
            cli,
            ["vault", "info", VAULT, "--chain-id", "1", "--block-number", str(BLOCK)],
        )

    assert result.exit_code == 0, result.output
    assert "Withdraw Manager: unknown (could not be read)" in result.output
    assert "Withdraw Manager: N/A" not in result.output
    assert "withdraw_manager could not be read" in result.output


class _UnpricedBreakdownRpc(_FailingRpc):
    """The batch pricing the breakdown's tokens fails: the only one that asks
    for the zero address, the token of the empty Morpho market."""

    def _fails(self, method: str, params: Sequence[object]) -> bool:
        if method != "eth_call":
            return False
        tx = params[0]
        assert isinstance(tx, dict)
        data = bytes.fromhex(str(tx.get("data") or tx.get("input"))[2:])
        return _selector("getAssetPrice(address)") + bytes(32) in data


@pytest.mark.parametrize("kind", _KINDS)
def test_unread_breakdown_prices_are_named_and_the_read_goes_on(kind):
    data = fetch_vault_data(_ctx(_UnpricedBreakdownRpc(kind)), VAULT, block=BLOCK)

    assert data.token_prices_usd is None
    assert data.failed_reads == ["token_prices"]
    assert data.morpho_positions
    (message,) = [
        f.message
        for f in validate_vault_state(data).findings
        if f.check == "incomplete_read"
    ]
    assert "token_prices could not be read: the position breakdown" in message


def test_a_programming_error_in_the_breakdown_prices_still_raises():
    class Broken(_UnpricedBreakdownRpc):
        def request(self, method: str, params: Sequence[object]) -> object:
            if self._fails(method, params):
                raise KeyError("bug")
            return FakeRpc.request(self, method, params)

    with pytest.raises(KeyError, match="bug"):
        fetch_vault_data(_ctx(Broken("rpc_error")), VAULT, block=BLOCK)


def test_an_aave_asset_whose_read_reverts_is_named_and_the_others_stay():
    other = _addr("aa0a")
    a_token = _addr("a70c")

    def reserve(args: bytes) -> bytes:
        if args != _word(ASSET):
            raise ContractRevertError("execution reverted")
        words = [_word(a_token) if i == 8 else bytes(32) for i in range(15)]
        return b"".join(words)

    answers: dict[tuple[str, bytes], Answer] = {
        (VAULT, _selector("getMarketSubstrates(uint256)")): lambda args: encode(
            ["bytes32[]"],
            [
                [_word(ASSET), _word(other)]
                if int.from_bytes(args) == IporFusionMarkets.AAVE_V3
                else _SUBSTRATES.get(MarketId(int.from_bytes(args)), [])
            ],
        ),
        (AAVE_POOL, _selector("getReserveData(address)")): reserve,
        (a_token, _selector("balanceOf(address)")): encode(["uint256"], [7]),
    }

    def handler(to: str, data: bytes) -> bytes:
        answer = answers.get((to, data[:4]))
        if answer is None:
            return _handler(to, data)
        return answer(data[4:]) if callable(answer) else answer

    rpc = FakeRpc(
        chain_id=1,
        block=BLOCK,
        timestamp=TIMESTAMP,
        handler=handler,
        storage=_storage(withdraw_manager_slot=True),
    )

    data = fetch_vault_data(_ctx(rpc), VAULT, block=BLOCK)

    assert data.aave_positions is not None
    positions = data.aave_positions[IporFusionMarkets.AAVE_V3]
    assert [p.asset for p in positions] == [ASSET]
    assert data.failed_reads == [
        f"aave_positions: {other} in market {IporFusionMarkets.AAVE_V3}"
    ]


@pytest.mark.parametrize("kind", _KINDS)
def test_a_failed_role_scan_is_shown_as_unavailable_not_as_a_failed_read(kind):
    """Display only, and a provider that refuses `eth_getLogs` would otherwise
    put a warning on every vault."""
    rpc = _FailingRpc(kind, method="eth_getLogs")

    data = fetch_vault_data(_ctx(rpc), VAULT, block=BLOCK)

    assert data.role_accounts is None
    assert data.failed_reads == []
