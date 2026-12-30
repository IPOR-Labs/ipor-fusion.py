"""Decimals are a ``uint8``, so 255 is a legal answer: a read that scales by
them must neither end the whole read nor raise out of an optional one."""

from __future__ import annotations

import json
from fractions import Fraction
from unittest.mock import patch

import pytest
from _fake_rpc import FakeRpc
from click.testing import CliRunner
from eth_abi import decode, encode
from eth_utils import (
    function_signature_to_4byte_selector,
    keccak,
    to_checksum_address,
)
from test_vault_info_fetched_golden import (
    ASSET,
    BLOCK,
    CHAIN,
    ORACLE,
    STORAGE,
    TIMESTAMP,
    VAULT,
    Answer,
    _addr,
    _address,
    _uint,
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
from ipor_fusion.errors import ContractRevertError
from ipor_fusion.readers.oracle_mapping import build_oracle_mapping
from ipor_fusion.types import ChainId, MarketId
from ipor_fusion.validation import validate_vault_state

_BALANCE_FUSES_SLOT = 0x150144DD6AF711BAC4392499881EC6649090601BD196A5ECE5174C1400B1F700
TOKEN = _addr("70c")
ERC20_FUSE = _addr("ba07")
FEED = _addr("feed")
ERC4626 = _addr("4627")
SHARE = _addr("5a4e")


def _ctx(
    overrides: dict[tuple[str, str], Answer], storage: dict[tuple[str, int], bytes]
) -> Web3Context:
    answers: dict[tuple[str, bytes], Answer] = {
        (to, function_signature_to_4byte_selector(signature)): answer
        for (to, signature), answer in {**CHAIN, **overrides}.items()
    }

    def handler(to: str, data: bytes) -> bytes:
        answer = answers.get((to, data[:4]))
        if answer is None:
            raise ContractRevertError("not implemented")
        return answer(data[4:]) if callable(answer) else answer

    rpc = FakeRpc(
        chain_id=1, block=BLOCK, timestamp=TIMESTAMP, handler=handler, storage=storage
    )
    return Web3Context(rpc, chain_id=ChainId(1), cache=NullCache())


def _erc20_vault(asset_decimals: int, token_balance: int, asset_usd: int = 1):
    """The golden vault holding ``token_balance`` of a 0-decimals $1 token in
    its ERC20_VAULT_BALANCE market, the underlying at ``asset_usd`` dollars."""
    market = IporFusionMarkets.ERC20_VAULT_BALANCE
    substrates = {MarketId(market): [_word(TOKEN)]}
    storage = {(str(a), slot): value for (a, slot), value in STORAGE.items()}
    slot = keccak(encode(["uint256", "uint256"], [market, _BALANCE_FUSES_SLOT]))
    storage[(VAULT, int.from_bytes(slot))] = _word(ERC20_FUSE)
    markets = [IporFusionMarkets.ERC4626_0001, market]
    prices = {TOKEN: 1, ASSET: asset_usd}

    def price(args: bytes) -> bytes:
        (token,) = decode(["address"], args)
        usd = prices[to_checksum_address(token)]
        return encode(["uint256", "uint256"], [usd * 10**8, 8])

    ctx = _ctx(
        {
            (VAULT, "getActiveMarketsInBalanceFuses()"): encode(
                ["uint256[]"], [markets]
            ),
            (VAULT, "getMarketSubstrates(uint256)"): lambda args: encode(
                ["bytes32[]"],
                [substrates.get(MarketId(int.from_bytes(args)), [])],
            ),
            (ASSET, "decimals()"): _uint(asset_decimals),
            (TOKEN, "decimals()"): _uint(0),
            (TOKEN, "balanceOf(address)"): _uint(token_balance),
            (ORACLE, "getAssetPrice(address)"): price,
        },
        storage,
    )
    return fetch_vault_data(ctx, VAULT)


@pytest.mark.parametrize(
    ("asset_decimals", "token_balance", "asset_usd", "expected"),
    [
        (6, 123, 1, 123 * 10**6),
        (18, 10**30 + 7, 1, int(float(10**30 + 7) * 10**18)),
        (6, 100, 3, int(100 / 3 * 10**6)),
        (255, 123, 1, int(123.0 * 10**255)),
        # Past a float: exact. 2**200 is a float, so is the whole input.
        (255, 2**200, 1, 2**200 * 10**255),
        (255, 2**200, 3, int(Fraction(2**200 * 10**255, 3))),
        (255, 2**200, 7, int(Fraction(2**200 * 10**255, 7))),
    ],
)
def test_erc20_holdings_are_valued_in_an_asset_of_any_decimals(
    asset_decimals: int, token_balance: int, asset_usd: int, expected: int
) -> None:
    data = _erc20_vault(asset_decimals, token_balance, asset_usd)

    assert data.erc20.value_in_asset == expected
    assert data.erc20.unpriced_tokens == ()
    validate_vault_state(data)
    json.dumps(build_vault_info_json(data), allow_nan=False)


def _share_price_ctx(total_assets: int, asset_usd_raw: int) -> Web3Context:
    """One share of 255 decimals in raw units, backing ``total_assets`` of an
    asset of 0 decimals priced at ``asset_usd_raw`` (0 decimals)."""
    return _ctx(
        {
            (VAULT, "decimals()"): _uint(255),
            (VAULT, "totalSupply()"): _uint(1),
            (VAULT, "totalAssets()"): _uint(total_assets),
            (ASSET, "decimals()"): _uint(0),
            (ORACLE, "getAssetPrice(address)"): encode(
                ["uint256", "uint256"], [asset_usd_raw, 0]
            ),
        },
        {(str(a), slot): value for (a, slot), value in STORAGE.items()},
    )


@pytest.mark.parametrize(
    ("total_assets", "asset_usd_raw", "keys"),
    [
        (10**60, 1, None),
        (10**60, 0, None),
        # A price a float holds, but not its USD value.
        (10**45, 10**70, {"asset"}),
        (10**3, 1, {"asset", "usd"}),
    ],
    ids=["infinite", "infinite_at_0_usd", "infinite_usd", "finite"],
)
def test_a_share_price_no_float_holds_is_not_given(
    total_assets: int,
    asset_usd_raw: int,
    keys: set[str] | None,
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(config_store, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config_store, "CONFIG_FILE", tmp_path / "config" / "c.json")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    save_config(FusionConfig(providers={"1": "https://rpc.invalid"}))
    ctx = _share_price_ctx(total_assets, asset_usd_raw)

    document = build_vault_info_json(fetch_vault_data(ctx, VAULT))
    json.dumps(document, allow_nan=False)
    share_price = document["share_price"]
    assert (None if share_price is None else set(share_price)) == keys

    with (
        patch.object(Web3Context, "from_url", return_value=ctx),
        patch("ipor_fusion.cli.vault_cmd._auto_save_vault", autospec=True),
    ):
        result = CliRunner().invoke(cli, ["vault", "info", VAULT, "--chain-id", "1"])
    assert result.exit_code == 0, result.output
    lines = [x for x in result.output.splitlines() if x.startswith("Share Price:")]
    assert len(lines) == (keys is not None)
    assert all(("$" in line) == ("usd" in (keys or ())) for line in lines)
    assert not any(word in line for line in lines for word in ("inf", "nan"))


def _mapping(share_decimals: int):
    def one_share(args: bytes) -> bytes:
        if decode(["uint256"], args) != (10**share_decimals,):
            raise ContractRevertError("not one share")
        return _uint(1_040_000)

    ctx = _ctx(
        {
            (ORACLE, "getConfiguredAssets()"): encode(["address[]"], [[SHARE]]),
            (ORACLE, "getSourceOfAssetPrice(address)"): _address(FEED),
            (FEED, "vault()"): _address(ERC4626),
            (ERC4626, "asset()"): _address(ASSET),
            (ERC4626, "decimals()"): _uint(share_decimals),
            (ERC4626, "convertToAssets(uint256)"): one_share,
        },
        {},
    )
    mapping = build_oracle_mapping(ctx.at_block(BLOCK), VAULT, effective_block=BLOCK)
    (node,) = mapping.configured_assets
    return node


@pytest.mark.parametrize("share_decimals", [0, 18, 77])
def test_the_rate_of_one_share_is_read(share_decimals: int) -> None:
    node = _mapping(share_decimals)

    assert node.source_type == "ERC4626PriceFeed"
    assert node.source_detail == {
        "vault": ERC4626,
        "underlying": ASSET,
        "share_decimals": share_decimals,
        "rate": "1040000",
    }


@pytest.mark.parametrize("share_decimals", [78, 255])
def test_a_share_no_uint256_holds_has_no_rate(share_decimals: int) -> None:
    node = _mapping(share_decimals)

    assert node.status == "partial"
    assert node.reason == "erc4626_rate_unreadable"
    assert node.source_detail is not None
    assert node.source_detail.get("share_decimals") == share_decimals
    assert node.source_detail.get("rate") is None
