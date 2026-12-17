"""`read_morpho_vault` against live chains at a finalized block: what the
vault and Morpho Blue report themselves must agree with what the reader
assembled.

Each chain is skipped without its provider (failed when the run requires it,
see `_live`); CI supplies Ethereum, Base and Arbitrum, the others run where
their ``*_PROVIDER_URL`` is set. Checked, for MetaMorpho V1 and Vault V2
with each kind of adapter:

- a V1's markets are those of its withdraw queue, in that order; each
  market's state with interest accrued to the block equals what Morpho Blue's
  own `accrueInterest` leaves; and the vault's supply sums, with the losses
  a v1.1 vault keeps in ``lostAssets``, to the totalAssets() it reports;
- a V2 cap's id is the hash of its id data; its totalAssets() never exceeds
  idle plus what its adapters hold (it may lag them: ``maxRate`` caps its
  growth); its adapters are of the kind expected;
- every allocator and sentinel listed is one the vault confirms, unless the
  event scan could not finish (``event_scan_error``), when none is listed;
- liquidity never exceeds the vault's total assets, nor what its liquidity
  adapter holds on top of the idle assets.

HyperEVM nodes run `eth_call` a few seconds past the block's timestamp, so
there the vault's totalAssets() includes those seconds of interest that the
snapshot, accrued to the block's timestamp, does not.
"""

from __future__ import annotations

from functools import cache

import pytest
from _live import provider_url
from eth_abi import decode, encode
from eth_utils import function_signature_to_4byte_selector, keccak
from web3 import Web3
from web3.exceptions import ContractLogicError
from web3.types import Timestamp

from ipor_fusion import MULTICALL3_ADDRESS, Web3Context, read_morpho_vault
from ipor_fusion.morpho_api import VaultV1Info, VaultV2Info
from ipor_fusion.readers.morpho import (
    MorphoMarketParams,
    MorphoReader,
    accrue_interest,
    irm_borrow_rate_call,
)
from ipor_fusion.readers.morpho_vault_contracts import MorphoVaultContract
from ipor_fusion.types import MorphoBlueMarketId

ETHEREUM = ("ETHEREUM_PROVIDER_URL", 1)
BASE = ("BASE_PROVIDER_URL", 8453)
ARBITRUM = ("ARBITRUM_PROVIDER_URL", 42161)
HYPEREVM = ("HYPEREVM_PROVIDER_URL", 999)
POLYGON = ("POLYGON_PROVIDER_URL", 137)
UNICHAIN = ("UNICHAIN_PROVIDER_URL", 130)
KATANA = ("KATANA_PROVIDER_URL", 747474)
OPTIMISM = ("OPTIMISM_PROVIDER_URL", 10)
MONAD = ("MONAD_PROVIDER_URL", 143)
WORLDCHAIN = ("WORLDCHAIN_PROVIDER_URL", 480)


def _v1(chain: tuple[str, int], address: str, name: str) -> object:
    return pytest.param(chain, address, id=name)


V1_VAULTS = [
    _v1(ETHEREUM, "0xBEEF01735c132Ada46AA9aA4c54623cAA92A64CB", "eth-steak-usdc"),
    _v1(BASE, "0xeE8F4eC5672F09119b96Ab6fB59C27E1b7e44b61", "base-gauntlet-usdc"),
    _v1(ARBITRUM, "0xC3415c9231Dad88F8146107372143f6dAE042967", "arb-frob-usdc"),
    _v1(HYPEREVM, "0x8A862fD6c12f9ad34C9c2ff45AB2b6712e8CEa27", "hyperevm-felix-usdc"),
    _v1(POLYGON, "0x781FB7F6d845E3bE129289833b04d43Aa8558c42", "polygon-compound-usdc"),
    # Older than what a provider capping eth_getLogs at 10k blocks can scan.
    _v1(
        UNICHAIN, "0x38f4f3B6533de0023b9DCd04b02F93d36ad1F9f9", "unichain-gauntlet-usdc"
    ),
    _v1(KATANA, "0x61D4F9D3797BA4dA152238c53a6f93Fb665C3c1d", "katana-steak-usdc"),
    # v1.1 vaults that keep losses in lostAssets.
    _v1(OPTIMISM, "0x3520E1a10038131A3C00Bf2158835A75e929642d", "op-moonwell-usdc"),
    _v1(MONAD, "0xBC03E505EE65f9fAa68a2D7e5A74452858C16D29", "monad-steak-ausd"),
    _v1(WORLDCHAIN, "0xb1E80387EbE53Ff75a89736097D34dC8D9E9045B", "world-re7-usdc"),
]


def _v2(chain: tuple[str, int], address: str, adapter: str, name: str) -> object:
    return pytest.param(chain, address, adapter, id=name)


V2_VAULTS = [
    _v2(
        ETHEREUM,
        "0xB885F6d448dA7E2C642Ec31190B629E40E87B069",
        "MorphoMarketV1",
        "eth-yearn-og-usdc",
    ),
    _v2(
        ETHEREUM,
        "0x029ffaec0A46e72eB1d2b7Cb126505739f7Cf02e",
        "MorphoVaultV2",
        "eth-nested-v2",
    ),
    _v2(
        BASE,
        "0xbeeff2490FEffa212faC2f6553682C219E6a8845",
        "MorphoMarketV1",
        "base-steak-high-yield",
    ),
    _v2(
        BASE, "0x2Ba14b2e1E7D2189D3550b708DFCA01f899f33c1", "MetaMorpho", "base-ousd-v2"
    ),
    _v2(
        BASE,
        "0x189A1a23F46321a196646314E6a078a404513C8F",
        "MorphoVaultV2",
        "base-splits-earn",
    ),
    _v2(
        ARBITRUM,
        "0xbeeFf72B77e7584a450E887125F25E8D8819016a",
        "MorphoMarketV1",
        "arb-steak-usdg",
    ),
    _v2(
        HYPEREVM,
        "0x51254785367d73A10a2Ea7d44B8e97b749BfbE8b",
        "MorphoMarketV1",
        "hyperevm-felix-v2",
    ),
    _v2(
        POLYGON,
        "0x902Af532d51D4983DBf9B8E29d1f01E430B24435",
        "MorphoMarketV1",
        "polygon-feather-brz",
    ),
    _v2(
        KATANA,
        "0xca44cbe1FB03691d43d2d93AA460e2fCB03878fE",
        "MorphoMarketV1",
        "katana-yearn-og-usdc",
    ),
    _v2(
        MONAD,
        "0x78999cc96d2Ba0341588C60CcB0E91c6C33CF371",
        "MorphoMarketV1",
        "monad-hyperithm-usdc",
    ),
]

_MARKET_PARAMS = "(address,address,address,address,uint256)"


@cache
def _ctx(chain: tuple[str, int]) -> Web3Context:
    env, chain_id = chain
    ctx = Web3Context.from_url(provider_url(env))
    assert ctx.chain_id == chain_id
    return ctx.at_block(ctx.web3.eth.get_block("finalized")["number"])


def _confirms(ctx: Web3Context, vault: str, getter: str, account: str) -> bool:
    return (
        MorphoVaultContract(Web3.to_checksum_address(vault))
        .has_role(getter, Web3.to_checksum_address(account))
        .call(ctx)
    )


def _lost_assets(ctx: Web3Context, vault: MorphoVaultContract) -> int:
    """A v1.1 vault's ``lostAssets``; 0 for a v1.0 one, which has none."""
    try:
        return vault.uint("lostAssets").call(ctx)
    except ContractLogicError:
        return 0


def _accrued_by_morpho(
    ctx: Web3Context, morpho: str, market_id: MorphoBlueMarketId, p: MorphoMarketParams
) -> tuple[int, ...]:
    """The market as Morpho Blue's own `accrueInterest` leaves it: both run
    in one Multicall3 `aggregate3`, so the second call sees the first's
    writes, and nothing is sent."""
    selector = function_signature_to_4byte_selector
    params = (p.loan_token, p.collateral_token, p.oracle, p.irm, p.lltv)
    calls = [
        (
            morpho,
            False,
            selector(f"accrueInterest({_MARKET_PARAMS})")
            + encode([_MARKET_PARAMS], [params]),
        ),
        (morpho, False, selector("market(bytes32)") + bytes.fromhex(market_id[2:])),
    ]
    out = ctx.web3.eth.call(
        {
            "to": MULTICALL3_ADDRESS,
            "data": selector("aggregate3((address,bool,bytes)[])")
            + encode(["(address,bool,bytes)[]"], [calls]),
        },
        ctx.default_block,
    )
    ((_, _), (_, market)) = decode(["(bool,bytes)[]"], out)[0]
    return tuple(decode(["uint128"] * 6, market))


@pytest.mark.parametrize(("chain", "address"), V1_VAULTS)
def test_a_metamorpho_v1_matches_what_it_reports(
    chain: tuple[str, int], address: str
) -> None:
    ctx = _ctx(chain)
    vault_address = Web3.to_checksum_address(address)
    info = read_morpho_vault(ctx, vault_address)

    assert isinstance(info, VaultV1Info)
    vault = MorphoVaultContract(vault_address)
    queue = [
        vault.withdraw_queue(i).call(ctx)
        for i in range(vault.uint("withdrawQueueLength").call(ctx))
    ]
    assert [a.market_id for a in info.allocations] == queue
    if info.event_scan_error is None:
        assert info.allocators
        assert all(_confirms(ctx, address, "isAllocator", a) for a in info.allocators)
    else:
        assert info.allocators == []
    for allocation in info.allocations:
        assert allocation.supply_assets <= allocation.market_supply_assets
    total = sum(a.supply_assets for a in info.allocations) + _lost_assets(ctx, vault)
    if chain == HYPEREVM:
        assert total == pytest.approx(info.total_assets, rel=1e-6)
    else:
        assert total == info.total_assets


@pytest.mark.parametrize(("chain", "address"), V1_VAULTS[:3])
def test_interest_is_accrued_as_morpho_blue_accrues_it(
    chain: tuple[str, int], address: str
) -> None:
    ctx = _ctx(chain)
    vault = MorphoVaultContract(Web3.to_checksum_address(address))
    morpho = vault.address_of("MORPHO").call(ctx)
    reader = MorphoReader(morpho)
    now = Timestamp(ctx.get_block()["timestamp"])
    for i in range(vault.uint("withdrawQueueLength").call(ctx)):
        market_id = vault.withdraw_queue(i).call(ctx)
        params = reader.market_params(market_id).call(ctx)
        market = reader.market(market_id).call(ctx)
        rate = (
            irm_borrow_rate_call(params, market).call(ctx) if int(params.irm, 16) else 0
        )
        mine = accrue_interest(market, rate, now)

        assert (
            mine.total_supply_assets,
            mine.total_supply_shares,
            mine.total_borrow_assets,
            mine.total_borrow_shares,
        ) == _accrued_by_morpho(ctx, morpho, market_id, params)[:4]


@pytest.mark.parametrize(("chain", "address", "adapter_type"), V2_VAULTS)
def test_a_vault_v2_matches_what_it_reports(
    chain: tuple[str, int], address: str, adapter_type: str
) -> None:
    ctx = _ctx(chain)
    info = read_morpho_vault(ctx, Web3.to_checksum_address(address))

    assert isinstance(info, VaultV2Info)
    assert info.caps
    for cap in info.caps:
        assert "0x" + keccak(bytes.fromhex(cap.id_data[2:])).hex() == cap.cap_id
    if info.event_scan_error is None:
        assert all(_confirms(ctx, address, "isAllocator", a) for a in info.allocators)
        assert all(_confirms(ctx, address, "isSentinel", a) for a in info.sentinels)
    else:
        assert (info.allocators, info.sentinels) == ([], [])
    assert info.total_assets <= info.idle_assets + sum(a.assets for a in info.adapters)
    assert info.idle_assets <= info.liquidity <= info.total_assets
    held = info.liquidity_adapter.assets if info.liquidity_adapter else 0
    assert info.liquidity - info.idle_assets <= held
    assert adapter_type in {a.adapter_type for a in info.adapters}
    assert all(a.adapter_type != "Unknown" for a in info.adapters)
