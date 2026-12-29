"""Morpho Vault V2 read from the chain (`read_vault_v2`)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from eth_abi import decode
from eth_abi.exceptions import DecodingError
from eth_typing import ChecksumAddress
from eth_utils import keccak

from ipor_fusion.abi_encoding import encode
from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.erc20 import ERC20
from ipor_fusion.core.multicall import BatchValue, Multicall3
from ipor_fusion.morpho_api import (
    VaultV2Adapter,
    VaultV2Cap,
    VaultV2Info,
    decode_vault_v2_cap,
)
from ipor_fusion.readers.morpho import (
    SECONDS_PER_YEAR,
    WAD,
    MorphoMarketParams,
    MorphoReader,
    accrue_interest,
    irm_borrow_rate_call,
    morpho_blue_market_id,
    to_assets_down,
)
from ipor_fusion.readers.morpho_vault_contracts import (
    CAP_ID_TOPIC,
    SET_IS_ALLOCATOR,
    SET_IS_SENTINEL,
    MorphoVaultContract,
    VaultV2CapId,
    checked_decimals,
    checked_length,
    checksum,
    confirmed,
    logged_accounts,
    logged_caps,
    optional_address,
    read_tokens,
    snapshot,
    vault_logs,
)
from ipor_fusion.types import ZERO_ADDRESS, Amount, Timestamp

# `VaultV2Adapter.adapter_type`, by what the adapter answers: a Morpho Blue
# market adapter lists its markets, a vault adapter names the ERC-4626 vault
# it deposits into, a MetaMorpho V1 or another Vault V2.
ADAPTER_MORPHO_MARKET_V1 = "MorphoMarketV1"
ADAPTER_META_MORPHO = "MetaMorpho"
ADAPTER_MORPHO_VAULT_V2 = "MorphoVaultV2"
ADAPTER_UNKNOWN = "Unknown"


@dataclass(slots=True)
class _Head:
    name: BatchValue[str]
    symbol: BatchValue[str]
    asset: BatchValue[ChecksumAddress]
    decimals: BatchValue[int]
    total_assets: BatchValue[int]
    owner: BatchValue[ChecksumAddress]
    curator: BatchValue[ChecksumAddress]
    performance_fee: BatchValue[int]
    performance_fee_recipient: BatchValue[ChecksumAddress]
    management_fee: BatchValue[int]
    management_fee_recipient: BatchValue[ChecksumAddress]
    max_rate: BatchValue[int]
    adapters_length: BatchValue[int]
    liquidity_adapter: BatchValue[ChecksumAddress]
    liquidity_data: BatchValue[bytes]


def _read_head(ctx: Web3Context, vault: MorphoVaultContract) -> _Head:
    batch = Multicall3(ctx).batch()
    address, uint = vault.address_of, vault.uint
    head = _Head(
        name=batch.add(vault.text("name")),
        symbol=batch.add(vault.text("symbol")),
        asset=batch.add(address("asset")),
        decimals=batch.add(uint("decimals")),
        total_assets=batch.add(uint("totalAssets")),
        owner=batch.add(address("owner")),
        curator=batch.add(address("curator")),
        performance_fee=batch.add(uint("performanceFee")),
        performance_fee_recipient=batch.add(address("performanceFeeRecipient")),
        management_fee=batch.add(uint("managementFee")),
        management_fee_recipient=batch.add(address("managementFeeRecipient")),
        max_rate=batch.add(uint("maxRate")),
        adapters_length=batch.add(uint("adaptersLength")),
        liquidity_adapter=batch.add(address("liquidityAdapter")),
        liquidity_data=batch.add(vault.raw("liquidityData")),
    )
    batch.run()
    return head


@dataclass(slots=True)
class _Adapter:
    address: ChecksumAddress
    real_assets: int
    inner_vault: ChecksumAddress | None
    inner_is_v2: bool
    morpho: ChecksumAddress | None
    lists_markets: bool

    @property
    def kind(self) -> str:
        if self.inner_vault is not None:
            return ADAPTER_MORPHO_VAULT_V2 if self.inner_is_v2 else ADAPTER_META_MORPHO
        if self.lists_markets:
            return ADAPTER_MORPHO_MARKET_V1
        return ADAPTER_UNKNOWN

    def snapshot(self) -> VaultV2Adapter:
        return VaultV2Adapter(
            address=self.address,
            adapter_type=self.kind,
            assets=Amount(self.real_assets),
            inner_vault=self.inner_vault,
        )


def _read_adapters(
    ctx: Web3Context, addresses: Sequence[ChecksumAddress]
) -> list[_Adapter]:
    """Each adapter's assets and kind, told by the getters it answers."""
    batch = Multicall3(ctx).batch()
    reads = []
    for address in addresses:
        adapter = MorphoVaultContract(address)
        reads.append(
            (
                batch.add(adapter.uint("realAssets")),
                batch.try_add(adapter.address_of("morphoVaultV1")),
                batch.try_add(adapter.uint("marketIdsLength")),
                batch.try_add(adapter.address_of("morpho")),
            )
        )
    batch.run()
    inner_kind = Multicall3(ctx).batch()
    inner_v2 = [
        inner_kind.try_add(MorphoVaultContract(inner.value).uint("adaptersLength"))
        if inner.value is not None
        else None
        for (_, inner, _, _) in reads
    ]
    inner_kind.run()
    return [
        _Adapter(
            address=address,
            real_assets=real.value,
            inner_vault=inner.value,
            inner_is_v2=is_v2 is not None and is_v2.value is not None,
            morpho=morpho.value,
            lists_markets=markets.value is not None,
        )
        for address, (real, inner, markets, morpho), is_v2 in zip(
            addresses, reads, inner_v2, strict=True
        )
    ]


def _liquidity_market(data: bytes) -> MorphoMarketParams | None:
    """The Morpho Blue market a market adapter's liquidity data names."""
    try:
        ((loan, collateral, oracle, irm, lltv),) = decode(
            ["(address,address,address,address,uint256)"], data
        )
    except (DecodingError, OverflowError):
        return None
    return MorphoMarketParams(
        loan_token=checksum(loan),
        collateral_token=checksum(collateral),
        oracle=checksum(oracle),
        irm=checksum(irm),
        lltv=lltv,
    )


# How many Vault V2 deep `_withdrawable` follows liquidity adapters that
# deposit into another Vault V2; past it, such an adapter counts as nothing.
_MAX_NESTING = 3
_PRICE_SCALE = 18
# More markets than the adapters of any vault hold together: bogus
# marketIdsLength() answers must not turn into millions of reads.
_MAX_VAULT_MARKETS = 1_000
_MAX_UINT256_POWER = 77  # 10**77 < 2**256 < 10**78


def _price_exponent(share_decimals: int, asset_decimals: int) -> int:
    """How many share units (a power of ten) to price: 1e18 whole shares, so
    that rounding to whole asset units costs no precision even for an asset
    with few decimals, within a uint256 both for the shares asked and for the
    assets answered at a share price below 10."""
    return min(
        share_decimals + _PRICE_SCALE,
        _MAX_UINT256_POWER,
        max(0, _MAX_UINT256_POWER - 1 + share_decimals - asset_decimals),
    )


def _withdrawable(
    ctx: Web3Context,
    adapter: _Adapter | None,
    data: bytes,
    depth: int,
    now: Timestamp,
) -> int:
    """What the liquidity adapter can hand back now, up to what it holds: of
    an inner MetaMorpho V1, its ``maxWithdraw``; of an inner Vault V2 (whose
    ``maxWithdraw`` is always 0), that vault's own idle assets and liquidity
    adapter; of a Morpho Blue market adapter, its supply in the market its
    liquidity data names, up to that market's free liquidity. 0 for any
    other adapter."""
    if adapter is None:
        return 0
    if adapter.inner_vault is not None:
        if not adapter.inner_is_v2:
            inner = MorphoVaultContract(adapter.inner_vault)
            return inner.of_account("maxWithdraw", adapter.address).call(ctx)
        if depth <= 0:
            return 0
        return min(
            adapter.real_assets, _liquidity(ctx, adapter.inner_vault, depth - 1, now)
        )
    params = _liquidity_market(data)
    if params is None or adapter.morpho is None:
        return 0
    market_id = morpho_blue_market_id(params)
    morpho = MorphoReader(adapter.morpho)
    batch = Multicall3(ctx).batch()
    position = batch.add(morpho.position(market_id, adapter.address))
    market = batch.add(morpho.market(market_id))
    batch.run()
    rate = (
        irm_borrow_rate_call(params, market.value).call(ctx)
        if params.irm != ZERO_ADDRESS
        else 0
    )
    state = accrue_interest(market.value, rate, now)
    supplied = to_assets_down(
        position.value.supply_shares,
        state.total_supply_assets,
        state.total_supply_shares,
    )
    return max(min(supplied, state.total_supply_assets - state.total_borrow_assets), 0)


def _liquidity(
    ctx: Web3Context, vault: ChecksumAddress, depth: int, now: Timestamp
) -> int:
    """A Vault V2's idle assets plus what its liquidity adapter can hand back."""
    contract = MorphoVaultContract(vault)
    batch = Multicall3(ctx).batch()
    asset = batch.add(contract.address_of("asset"))
    adapter = batch.add(contract.address_of("liquidityAdapter"))
    data = batch.add(contract.raw("liquidityData"))
    batch.run()
    idle = ERC20(asset.value).balance_of(vault).call(ctx)
    if adapter.value == ZERO_ADDRESS:
        return idle
    (reads,) = _read_adapters(ctx, [adapter.value])
    return idle + _withdrawable(ctx, reads, data.value, depth, now)


def _adapter_caps(
    ctx: Web3Context, adapters: Sequence[_Adapter]
) -> dict[VaultV2CapId, bytes]:
    """The cap ids the vault's adapters allocate under, from the adapters'
    own getters, as Vault V2 adapters build them: the adapter's own id, and
    for a market adapter each market it holds by its market params and by
    its collateral token. Only an addition to the vault's events: a getter
    an adapter does not answer drops what it would have named, never the
    snapshot. At most 1,000 markets are asked for over all adapters, in
    adapter order; the rest are dropped the same way. A cap set on a market
    no adapter holds yet, or past that total, is found only in the events."""
    datas = [encode(["string", "address"], ["this", a.address]) for a in adapters]
    holders = [a for a in adapters if a.lists_markets and a.morpho is not None]
    lengths = Multicall3(ctx).batch()
    counts = [
        lengths.try_add(MorphoVaultContract(a.address).uint("marketIdsLength"))
        for a in holders
    ]
    lengths.run()
    indexes: list[tuple[_Adapter, int]] = []
    for adapter, count in zip(holders, counts, strict=True):
        left = _MAX_VAULT_MARKETS - len(indexes)
        indexes += [(adapter, i) for i in range(min(count.value or 0, left))]
    listing = Multicall3(ctx).batch()
    ids = [
        (
            adapter,
            listing.try_add(
                MorphoVaultContract(adapter.address).market_id_at("marketIds", i)
            ),
        )
        for adapter, i in indexes
    ]
    listing.run()
    resolving = Multicall3(ctx).batch()
    held = [
        (
            adapter,
            resolving.try_add(
                MorphoReader(checksum(adapter.morpho)).market_params(market_id.value)
            ),
        )
        for adapter, market_id in ids
        if adapter.morpho is not None and market_id.value is not None
    ]
    resolving.run()
    for adapter, params in held:
        p = params.value
        if p is None:
            continue
        market = (p.loan_token, p.collateral_token, p.oracle, p.irm, p.lltv)
        datas.append(
            encode(["string", "address"], ["collateralToken", p.collateral_token])
        )
        datas.append(
            encode(
                ["string", "address", "(address,address,address,address,uint256)"],
                ["this/marketParams", adapter.address, market],
            )
        )
    return {VaultV2CapId(keccak(d)): d for d in datas}


def _read_caps(
    ctx: Web3Context,
    vault: MorphoVaultContract,
    caps: dict[VaultV2CapId, bytes],
) -> list[VaultV2Cap]:
    """The caps the vault holds at the block, by cap id: a cap whose absolute
    cap, relative cap and allocation are all 0 is gone and left out."""
    ids = sorted(caps)
    batch = Multicall3(ctx).batch()
    reads = [
        (
            batch.add(vault.by_cap_id("absoluteCap", cap_id)),
            batch.add(vault.by_cap_id("relativeCap", cap_id)),
            batch.add(vault.by_cap_id("allocation", cap_id)),
        )
        for cap_id in ids
    ]
    batch.run()
    return [
        decode_vault_v2_cap(
            cap_id="0x" + cap_id.hex(),
            id_data="0x" + caps[cap_id].hex(),
            absolute_cap=Amount(absolute.value),
            relative_cap_wad=relative.value,
            allocation=Amount(allocation.value),
        )
        for cap_id, (absolute, relative, allocation) in zip(ids, reads, strict=True)
        if absolute.value or relative.value or allocation.value
    ]


def read_vault_v2(ctx: Web3Context, vault: ChecksumAddress) -> VaultV2Info:
    """A Morpho Vault V2 at the context's block: roles and fees, its adapters
    with their assets, the caps it holds, idle assets and liquidity (idle
    plus what the liquidity adapter can hand back now).

    Allocators, sentinels and caps come from the vault's events and are read
    back at the block, caps also from what its adapters allocate under; when
    the event scan cannot finish, allocators and sentinels are left empty,
    caps are those of the adapters, and ``event_scan_error`` says why. ``max_apy``
    is ``maxRate`` compounded continuously over a year, ``management_fee``
    the per-second fee as a yearly fraction. Raises ``ValueError`` for more
    than 1,000 adapters.
    """
    return snapshot(ctx, lambda c, now: read_pinned_vault_v2(c, checksum(vault), now))


def read_pinned_vault_v2(
    ctx: Web3Context, vault: ChecksumAddress, now: Timestamp
) -> VaultV2Info:
    """`read_vault_v2` inside a `snapshot` at the block of ``now``."""
    contract = MorphoVaultContract(vault)
    head = _read_head(ctx, contract)
    adapters_length = checked_length(
        contract.address, "adaptersLength", head.adapters_length.value
    )

    listing = Multicall3(ctx).batch()
    listed = [
        listing.add(contract.address_at("adapters", i)) for i in range(adapters_length)
    ]
    listing.run()
    liquidity_address = head.liquidity_adapter.value
    addresses = [a.value for a in listed]
    extra = [liquidity_address] if liquidity_address not in addresses else []
    adapters = _read_adapters(ctx, addresses + [a for a in extra if a != ZERO_ADDRESS])
    by_address = {a.address: a for a in adapters}
    liquidity_adapter = by_address.get(liquidity_address)

    logs, scan_error = vault_logs(
        ctx, contract.address, [SET_IS_ALLOCATOR, SET_IS_SENTINEL, *CAP_ID_TOPIC]
    )
    token = read_tokens(ctx, [head.asset.value])[head.asset.value]
    idle = ERC20(head.asset.value).balance_of(contract.address).call(ctx)
    decimals = checked_decimals(contract.address, head.decimals.value)
    exponent = _price_exponent(decimals, token.decimals)
    assets = contract.of_shares("convertToAssets", 10**exponent).call(ctx)
    return VaultV2Info(
        address=contract.address,
        name=head.name.value,
        symbol=head.symbol.value,
        asset_address=head.asset.value,
        asset_symbol=token.symbol,
        asset_decimals=token.decimals,
        total_assets=Amount(head.total_assets.value),
        idle_assets=idle,
        liquidity=Amount(
            idle
            + _withdrawable(
                ctx, liquidity_adapter, head.liquidity_data.value, _MAX_NESTING, now
            )
        ),
        share_price=float(
            Fraction(assets * 10**decimals, 10 ** (exponent + token.decimals))
        ),
        max_apy=math.expm1(head.max_rate.value / WAD * SECONDS_PER_YEAR),
        performance_fee=head.performance_fee.value / WAD,
        performance_fee_recipient=optional_address(
            head.performance_fee_recipient.value
        ),
        management_fee=head.management_fee.value * SECONDS_PER_YEAR / WAD,
        management_fee_recipient=optional_address(head.management_fee_recipient.value),
        owner=head.owner.value,
        curator=optional_address(head.curator.value),
        allocators=confirmed(
            ctx, contract, "isAllocator", logged_accounts(logs, SET_IS_ALLOCATOR)
        ),
        sentinels=confirmed(
            ctx, contract, "isSentinel", logged_accounts(logs, SET_IS_SENTINEL)
        ),
        liquidity_adapter=liquidity_adapter.snapshot() if liquidity_adapter else None,
        adapters=[by_address[a].snapshot() for a in addresses],
        caps=_read_caps(
            ctx, contract, {**_adapter_caps(ctx, adapters), **logged_caps(logs)}
        ),
        event_scan_error=scan_error,
    )
