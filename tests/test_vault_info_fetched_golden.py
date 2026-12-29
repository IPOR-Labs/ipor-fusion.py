"""`fusion vault info --json`, the MCP `vault_info` tool and
`build_vault_info_json` end to end: `fetch_vault_data` runs unpatched over a
fake JSON-RPC chain (`_fake_rpc.FakeRpc`), so the golden pins what the real
fetch orchestration assembles, not a hand-built `VaultData`.

The vault holds idle USDC and one ERC4626 market, has a fee account and a
WithdrawManager; every other read answers as a contract without it would
(revert), and the log scans find no events. Regenerate the goldens with
`UPDATE_GOLDEN=1` only when an output change is intended (`tests/_golden.py`).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from unittest.mock import patch

import pytest
from _fake_rpc import FakeRpc
from _golden import FIXTURES, FrozenDatetime, assert_golden, mcp_tool_text
from click.testing import CliRunner
from eth_abi import decode, encode
from eth_utils import function_signature_to_4byte_selector, keccak, to_checksum_address

from ipor_fusion import (
    IporFusionMarkets,
    NullCache,
    Web3Context,
    build_vault_info_json,
    fetch_vault_data,
    vault_info,
)
from ipor_fusion.cli import config_store, vault_rendering
from ipor_fusion.cli.config_store import FusionConfig, save_config
from ipor_fusion.cli.main import cli
from ipor_fusion.core import rpc_codec
from ipor_fusion.core.plasma_vault import _TOTAL_ASSETS_IN_ALL_MARKETS_SLOT
from ipor_fusion.errors import ContractRevertError
from ipor_fusion.mcp.models import VaultInfoResponse
from ipor_fusion.types import ChainId, parse_plasma_vault_address
from ipor_fusion.validation import _failed_read_findings

GOLDEN = FIXTURES / "vault_info_golden"
BLOCK = 1_000
TIMESTAMP = 1_790_000_000
USDC = 10**6


def _addr(suffix: str) -> str:
    return to_checksum_address("0x" + suffix.rjust(40, "0"))


VAULT = parse_plasma_vault_address(_addr("7a017"))
ASSET = _addr("05dc")
ORACLE = _addr("0c1e")
ACCESS = _addr("acce55")
FUSE = _addr("f00e")
BALANCE_FUSE = _addr("ba1f")
TARGET_VAULT = _addr("4626")
FEE_ACCOUNT = _addr("feeacc")
FEE_MANAGER = _addr("feeaa9")
DAO = _addr("da0")
WITHDRAW_MANAGER = _addr("3d")
RESERVE_VAULT = _addr("62")
MARKET = IporFusionMarkets.ERC4626_0001

# PlasmaVault storage (ERC-7201): the balance fuse per market and the
# WithdrawManager, as `PlasmaVault.read_balance_fuses` and
# `read_withdraw_manager_address` read them.
_BALANCE_FUSES_SLOT = 0x150144DD6AF711BAC4392499881EC6649090601BD196A5ECE5174C1400B1F700
_WITHDRAW_MANAGER_SLOT = (
    0x465D2FF0062318FE6F4C7E9AC78CFCD70BC86A1D992722875EF83A9770513100
)


def _word(address: str) -> bytes:
    return bytes(12) + bytes.fromhex(address[2:])


STORAGE = {
    (
        VAULT,
        int.from_bytes(
            keccak(encode(["uint256", "uint256"], [MARKET, _BALANCE_FUSES_SLOT]))
        ),
    ): _word(BALANCE_FUSE),
    (VAULT, _WITHDRAW_MANAGER_SLOT): _word(WITHDRAW_MANAGER),
}


def _uint(value: int) -> bytes:
    return encode(["uint256"], [value])


def _address(value: str) -> bytes:
    return encode(["address"], [value])


# Market 62 has grants and no balance fuse.
_SUBSTRATES = {
    MARKET: [_word(TARGET_VAULT)],
    IporFusionMarkets.RESERVE_VAULT_BOOST: [_word(RESERVE_VAULT)],
}

Answer = bytes | Callable[[bytes], bytes]

CHAIN: dict[tuple[str, str], Answer] = {
    (VAULT, "decimals()"): _uint(8),
    (VAULT, "totalAssets()"): _uint(1_250 * USDC),
    (VAULT, "totalSupply()"): _uint(1_200 * 10**8),
    (VAULT, "asset()"): _address(ASSET),
    (VAULT, "getAccessManagerAddress()"): _address(ACCESS),
    (VAULT, "getFuses()"): encode(["address[]"], [[FUSE]]),
    (VAULT, "getInstantWithdrawalFuses()"): encode(["address[]"], [[FUSE]]),
    (VAULT, "name()"): encode(["string"], ["IPOR USDC Fetched"]),
    (VAULT, "getRewardsClaimManagerAddress()"): _address("0x" + "00" * 20),
    (VAULT, "getTotalSupplyCap()"): _uint(10**30),
    (VAULT, "getPriceOracleMiddleware()"): _address(ORACLE),
    (VAULT, "getActiveMarketsInBalanceFuses()"): encode(["uint256[]"], [[MARKET]]),
    (VAULT, "getMarketSubstrates(uint256)"): lambda args: encode(
        ["bytes32[]"], [_SUBSTRATES.get(decode(["uint256"], args)[0], [])]
    ),
    (VAULT, "getDependencyBalanceGraph(uint256)"): encode(["uint256[]"], [[]]),
    (VAULT, "totalAssetsInMarket(uint256)"): _uint(1_000 * USDC),
    (VAULT, "convertToAssets(uint256)"): lambda args: _uint(
        decode(["uint256"], args)[0] // 100
    ),
    (VAULT, "getPerformanceFeeData()"): encode(
        ["(address,uint16)"], [(FEE_ACCOUNT, 1_000)]
    ),
    (VAULT, "getManagementFeeData()"): encode(
        ["(address,uint16,uint32)"], [(FEE_ACCOUNT, 200, TIMESTAMP - 86_400)]
    ),
    (VAULT, "getUnrealizedManagementFee()"): _uint(3 * USDC),
    (TARGET_VAULT, "asset()"): _address(ASSET),
    (ASSET, "decimals()"): _uint(6),
    (ASSET, "symbol()"): encode(["string"], ["USDC"]),
    (ASSET, "balanceOf(address)"): _uint(250 * USDC),
    (ORACLE, "getAssetPrice(address)"): encode(["uint256", "uint256"], [10**8, 8]),
    (FUSE, "MARKET_ID()"): _uint(MARKET),
    (BALANCE_FUSE, "MARKET_ID()"): _uint(MARKET),
    (FEE_ACCOUNT, "FEE_MANAGER()"): _address(FEE_MANAGER),
    (WITHDRAW_MANAGER, "getWithdrawWindow()"): _uint(86_400),
    (WITHDRAW_MANAGER, "getRequestFee()"): _uint(10**15),
    (WITHDRAW_MANAGER, "getWithdrawFee()"): _uint(0),
    (WITHDRAW_MANAGER, "getSharesToRelease()"): _uint(5 * 10**8),
    (WITHDRAW_MANAGER, "getLastReleaseFundsTimestamp()"): _uint(TIMESTAMP - 3_600),
}
_BY_SELECTOR = {
    (to, function_signature_to_4byte_selector(signature)): answer
    for (to, signature), answer in CHAIN.items()
}


def _handler(to: str, data: bytes) -> bytes:
    answer = _BY_SELECTOR.get((to_checksum_address(to), data[:4]))
    if answer is None:
        raise ContractRevertError("not implemented")
    return answer(data[4:]) if callable(answer) else answer


def _ctx() -> Web3Context:
    rpc = FakeRpc(
        chain_id=1, block=BLOCK, timestamp=TIMESTAMP, handler=_handler, storage=STORAGE
    )
    return Web3Context(rpc, ChainId(1), cache=NullCache())


def _fake_chain_config(tmp_path, monkeypatch):
    """A config naming a provider for chain 1, no cache."""
    monkeypatch.setattr(config_store, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config_store, "CONFIG_FILE", tmp_path / "config" / "c.json")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    save_config(FusionConfig(providers={"1": "https://rpc.invalid"}))


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """A frozen clock over `_fake_chain_config`."""
    monkeypatch.setattr(vault_info, "datetime", FrozenDatetime)
    monkeypatch.setattr(vault_rendering, "datetime", FrozenDatetime)
    _fake_chain_config(tmp_path, monkeypatch)


def _document() -> str:
    data = fetch_vault_data(_ctx(), VAULT, block=BLOCK)
    return json.dumps(build_vault_info_json(data), indent=2) + "\n"


def test_fetched_document_matches_golden():
    assert_golden(GOLDEN / "fetched.json", _document())


def test_cli_json_matches_golden():
    with (
        patch.object(Web3Context, "from_url", return_value=_ctx()),
        patch("ipor_fusion.cli.vault_cmd._auto_save_vault", autospec=True),
    ):
        result = CliRunner().invoke(
            cli,
            ["vault", "info", VAULT, "--chain-id", "1"]
            + ["--block-number", str(BLOCK), "--json"],
        )
    assert result.exit_code == 0, result.output
    assert_golden(GOLDEN / "fetched.cli.json", result.output)
    # The command adds only the deployment lookup to the library's document.
    printed, built = json.loads(result.output), json.loads(_document())
    assert printed.pop("deployment") == {"error": "no-api-key"}
    assert built.pop("deployment") is None
    assert printed == built


def test_mcp_vault_info_matches_golden():
    with patch.object(Web3Context, "from_url", return_value=_ctx()):
        text = mcp_tool_text(
            "vault_info",
            {"vault_address": VAULT, "chain_id": 1, "block_number": BLOCK},
            VaultInfoResponse,
        )
    assert_golden(GOLDEN / "fetched.mcp.json", text)
    cli_document = (GOLDEN / "fetched.cli.json").read_text("utf-8")
    assert text == VaultInfoResponse.model_validate_json(cli_document).model_dump_json(
        indent=2
    )


def test_cli_text_lists_grants_of_a_market_without_balance_fuse():
    with (
        patch.object(Web3Context, "from_url", return_value=_ctx()),
        patch("ipor_fusion.cli.vault_cmd._auto_save_vault", autospec=True),
    ):
        result = CliRunner().invoke(
            cli,
            ["vault", "info", VAULT, "--chain-id", "1", "--block-number", str(BLOCK)],
        )
    assert result.exit_code == 0, result.output
    assert f"RESERVE_VAULT_BOOST (62):\n    {RESERVE_VAULT.lower()}" in (
        result.output.replace(RESERVE_VAULT, RESERVE_VAULT.lower())
    )


def test_a_noncanonical_word_is_shown_as_an_error(monkeypatch):
    dirty = b"\x01" + _word(TARGET_VAULT)[1:]
    monkeypatch.setitem(_SUBSTRATES, MARKET, [dirty])
    (entry,) = json.loads(_document())["substrates"]["ERC4626_0001 (100001)"]
    assert entry == {
        "raw": f"0x{dirty.hex()}",
        "error": True,
        "substrate_type": "noncanonical",
    }
    with (
        patch.object(Web3Context, "from_url", return_value=_ctx()),
        patch("ipor_fusion.cli.vault_cmd._auto_save_vault", autospec=True),
    ):
        result = CliRunner().invoke(
            cli,
            ["vault", "info", VAULT, "--chain-id", "1", "--block-number", str(BLOCK)],
        )
    assert result.exit_code == 0, result.output
    assert f"0x{dirty.hex()} [encoding error: noncanonical]" in result.output


_STORED_TOTAL = "stored_markets_total"
_FEE_MANAGER = "fee_manager"


class _RefusingRpc(FakeRpc):
    """Answers like the fake chain, except for the reads in ``refused``, which
    get a rate limit with a null ``data``, which web3 took for a revert."""

    def __init__(self, refused: str) -> None:
        super().__init__(
            chain_id=1,
            block=BLOCK,
            timestamp=TIMESTAMP,
            handler=_handler,
            storage=STORAGE,
        )
        self._refused = refused

    def _is_refused(self, method: str, params: object) -> bool:
        assert isinstance(params, list | tuple)
        if self._refused == _FEE_MANAGER:
            return method == "eth_call" and params[0]["to"] == FEE_ACCOUNT
        return (
            method == "eth_getStorageAt"
            and int(str(params[1]), 16) == _TOTAL_ASSETS_IN_ALL_MARKETS_SLOT
        )

    def request(self, method: str, params: Sequence[object]) -> object:
        if self._is_refused(method, params):
            error = {"code": -32005, "message": "rate limited", "data": None}
            answer = {"jsonrpc": "2.0", "id": 1, "error": error}
            return rpc_codec.unwrap(answer, 1, executes=method == "eth_call")
        return super().request(method, params)


@pytest.mark.parametrize("refused", (_STORED_TOTAL, _FEE_MANAGER))
def test_a_refused_optional_read_is_a_warning_not_an_absent_value(refused):
    ctx = Web3Context(_RefusingRpc(refused), ChainId(1), cache=NullCache())

    data = fetch_vault_data(ctx, VAULT, block=BLOCK)

    assert data.failed_reads == [refused]
    warnings = [f.message for f in _failed_read_findings(data)]
    assert len(warnings) == 1
    assert f"{refused} could not be read" in warnings[0]


def test_a_vault_that_answers_everything_has_no_failed_read():
    data = fetch_vault_data(_ctx(), VAULT, block=BLOCK)
    assert data.failed_reads == []
    assert data.fee_data is not None and data.fee_data.fee_manager == FEE_MANAGER


def test_a_fee_account_without_a_fee_manager_is_no_failed_read(monkeypatch):
    """A plain recipient address reverts (or answers nothing): the vault has no
    FeeManager, which is a fact and not a gap."""
    monkeypatch.delitem(
        _BY_SELECTOR,
        (FEE_ACCOUNT, function_signature_to_4byte_selector("FEE_MANAGER()")),
    )
    data = fetch_vault_data(_ctx(), VAULT, block=BLOCK)
    assert data.failed_reads == []
    assert data.fee_data is not None and data.fee_data.fee_manager is None
