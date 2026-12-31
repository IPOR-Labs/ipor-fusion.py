"""MetaMorpho V1 and Morpho Vault V2 read from the chain.

`read_morpho_vault` tells the two apart and returns the same `VaultV1Info` /
`VaultV2Info` snapshots of `ipor_fusion.morpho_api`, read at the context's
block. Getters give everything but two sets no getter lists: a vault's
allocators (and a V2's sentinels) and the caps a V2 holds. Both come from the
vault's own events (`SetIsAllocator`, `SetIsSentinel`, the cap increases and
decreases, which carry each cap's id data), scanned with
`Web3Context.get_logs`, and are then read back at the block: an address is
listed only while the vault still answers true for it, and a cap shows the
values the vault holds at that block.

Every read of one snapshot is pinned to one block, and amounts in Morpho Blue
markets include the interest accrued up to that block's timestamp, as
MetaMorpho's own ``totalAssets()`` counts them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from eth_typing import ChecksumAddress

from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.multicall import BatchValue, Multicall3
from ipor_fusion.errors import MorphoVaultNotFoundError
from ipor_fusion.morpho_api import (
    PUBLIC_ALLOCATOR_ADDRESSES,
    VaultFlowCap,
    VaultV1Info,
    VaultV1MarketAllocation,
    VaultV2Info,
)
from ipor_fusion.readers.morpho import (
    MorphoMarket,
    MorphoMarketParams,
    MorphoPosition,
    MorphoReader,
    accrue_interest,
    irm_borrow_rate_call,
    market_rates,
    to_assets_down,
)
from ipor_fusion.readers.morpho_vault_contracts import (
    SET_IS_ALLOCATOR,
    MorphoVaultContract,
    PublicAllocatorContract,
    Token,
    checked_length,
    checksum,
    confirmed,
    logged_accounts,
    optional_address,
    read_tokens,
    snapshot,
    vault_logs,
)
from ipor_fusion.readers.morpho_vault_v2 import read_pinned_vault_v2, read_vault_v2
from ipor_fusion.types import ZERO_ADDRESS, Amount, MorphoBlueMarketId, Timestamp

__all__ = ["read_meta_morpho_v1", "read_morpho_vault", "read_vault_v2"]


def read_morpho_vault(
    ctx: Web3Context, vault: ChecksumAddress
) -> VaultV1Info | VaultV2Info:
    """A MetaMorpho V1 or Morpho Vault V2 at the context's block, told apart
    by the getter each answers (``withdrawQueueLength()`` or
    ``adaptersLength()``).

    Raises `MorphoVaultNotFoundError` when ``vault`` answers neither, and
    ``ValueError`` when it claims a withdraw queue or adapter list of more
    than 1,000 entries.
    """
    return snapshot(ctx, lambda c, now: _read_any(c, checksum(vault), now))


def _read_any(
    ctx: Web3Context, vault: ChecksumAddress, now: Timestamp
) -> VaultV1Info | VaultV2Info:
    contract = MorphoVaultContract(vault)
    batch = Multicall3(ctx).batch()
    adapters = batch.try_add(contract.uint("adaptersLength"))
    queue = batch.try_add(contract.uint("withdrawQueueLength"))
    batch.run()
    if adapters.value is not None:
        return read_pinned_vault_v2(ctx, contract.address, now)
    if queue.value is not None:
        return _read_v1(ctx, contract.address, now)
    raise MorphoVaultNotFoundError(
        f"{contract.address} is neither a MetaMorpho V1 nor a Morpho Vault V2 "
        f"on chain {ctx.chain_id}: it answers neither withdrawQueueLength() "
        "nor adaptersLength()."
    )


@dataclass(slots=True)
class _Head:
    name: BatchValue[str]
    symbol: BatchValue[str]
    asset: BatchValue[ChecksumAddress]
    total_assets: BatchValue[int]
    fee: BatchValue[int]
    owner: BatchValue[ChecksumAddress]
    curator: BatchValue[ChecksumAddress]
    guardian: BatchValue[ChecksumAddress]
    fee_recipient: BatchValue[ChecksumAddress]
    morpho: BatchValue[ChecksumAddress]
    queue_length: BatchValue[int]


def _read_head(ctx: Web3Context, vault: MorphoVaultContract) -> _Head:
    batch = Multicall3(ctx).batch()
    address = vault.address_of
    head = _Head(
        name=batch.add(vault.text("name")),
        symbol=batch.add(vault.text("symbol")),
        asset=batch.add(address("asset")),
        total_assets=batch.add(vault.uint("totalAssets")),
        fee=batch.add(vault.uint("fee")),
        owner=batch.add(address("owner")),
        curator=batch.add(address("curator")),
        guardian=batch.add(address("guardian")),
        fee_recipient=batch.add(address("feeRecipient")),
        morpho=batch.add(address("MORPHO")),
        queue_length=batch.add(vault.uint("withdrawQueueLength")),
    )
    batch.run()
    return head


@dataclass(slots=True)
class _Market:
    market_id: MorphoBlueMarketId
    cap: BatchValue[tuple[int, bool, int]]
    position: BatchValue[MorphoPosition]
    state: BatchValue[MorphoMarket]
    params: BatchValue[MorphoMarketParams]
    flow_caps: BatchValue[tuple[int, int] | None] | None


def _read_markets(
    ctx: Web3Context,
    vault: MorphoVaultContract,
    morpho: MorphoReader,
    queue_length: int,
    public_allocator: PublicAllocatorContract | None,
) -> list[_Market]:
    """Every market of the withdraw queue, in queue order."""
    checked_length(vault.address, "withdrawQueueLength", queue_length)
    listing = Multicall3(ctx).batch()
    ids = [listing.add(vault.withdraw_queue(i)) for i in range(queue_length)]
    listing.run()
    batch = Multicall3(ctx).batch()
    markets = [
        _Market(
            market_id=mid.value,
            cap=batch.add(vault.config(mid.value)),
            position=batch.add(morpho.position(mid.value, vault.address)),
            state=batch.add(morpho.market(mid.value)),
            params=batch.add(morpho.market_params(mid.value)),
            flow_caps=(
                batch.try_add(public_allocator.flow_caps(vault.address, mid.value))
                if public_allocator is not None
                else None
            ),
        )
        for mid in ids
    ]
    batch.run()
    return markets


@dataclass(slots=True)
class _Accrued:
    state: MorphoMarket
    supply_apy: float


def _accrue(
    ctx: Web3Context, markets: Sequence[_Market], now: Timestamp
) -> list[_Accrued]:
    """Each market with its interest accrued to ``now`` and its supply APY,
    from one batch of IRM reads. An idle market (no IRM) accrues nothing; an
    IRM that does not answer fails the read, as it would fail every
    deposit and withdrawal in that market."""
    batch = Multicall3(ctx).batch()
    rates = [
        batch.add(irm_borrow_rate_call(m.params.value, m.state.value))
        if m.params.value.irm != ZERO_ADDRESS
        else None
        for m in markets
    ]
    batch.run()
    out = []
    for m, rate in zip(markets, rates, strict=True):
        rate_wad = rate.value if rate is not None else 0
        state = accrue_interest(m.state.value, rate_wad, now)
        out.append(_Accrued(state, market_rates(rate_wad, state).supply_apy))
    return out


def _allocation(
    market: _Market, accrued: _Accrued, tokens: dict[ChecksumAddress, Token]
) -> VaultV1MarketAllocation:
    state = accrued.state
    params = market.params.value
    loan = tokens[params.loan_token]
    return VaultV1MarketAllocation(
        market_id=market.market_id,
        lltv=params.lltv,
        loan_symbol=loan.symbol,
        loan_decimals=loan.decimals,
        collateral_symbol=tokens[params.collateral_token].symbol,
        market_supply_assets=state.total_supply_assets,
        market_borrow_assets=state.total_borrow_assets,
        market_supply_apy=accrued.supply_apy,
        supply_assets=to_assets_down(
            market.position.value.supply_shares,
            state.total_supply_assets,
            state.total_supply_shares,
        ),
        supply_cap=Amount(market.cap.value[0]),
    )


def _flow_caps(
    markets: Sequence[_Market],
) -> dict[MorphoBlueMarketId, tuple[int, int]]:
    """(maxIn, maxOut) of every market the PublicAllocator has a flow cap
    for; a market with both at 0 has none."""
    caps: dict[MorphoBlueMarketId, tuple[int, int]] = {}
    for m in markets:
        value = m.flow_caps.value if m.flow_caps is not None else None
        if value is not None and any(value):
            caps[m.market_id] = value
    return caps


def _public_allocator(
    ctx: Web3Context,
    vault: MorphoVaultContract,
    public_allocator: PublicAllocatorContract | None,
    flow_caps: dict[MorphoBlueMarketId, tuple[int, int]],
) -> VaultFlowCap | None:
    """The vault's PublicAllocator fee and admin; ``None`` when the chain has
    no PublicAllocator, or the vault has made it no allocator and set no
    admin, fee or flow cap there."""
    if public_allocator is None:
        return None
    batch = Multicall3(ctx).batch()
    fee = batch.try_add(public_allocator.fee(vault.address))
    admin = batch.try_add(public_allocator.admin(vault.address))
    is_allocator = batch.add(vault.has_role("isAllocator", public_allocator.address))
    batch.run()
    admin_address = optional_address(admin.value) if admin.value else None
    if (
        not is_allocator.value
        and admin_address is None
        and not fee.value
        and not flow_caps
    ):
        return None
    return VaultFlowCap(
        fee_wei=fee.value or 0,
        max_in=Amount(0),
        max_out=Amount(0),
        admin=admin_address,
    )


def read_meta_morpho_v1(ctx: Web3Context, vault: ChecksumAddress) -> VaultV1Info:
    """A MetaMorpho V1 vault at the context's block: roles and fee, every
    market of its withdraw queue with the vault's supply and cap and the
    market's supply APY, and its PublicAllocator fee, admin and flow caps.

    Allocators come from the vault's `SetIsAllocator` events and are those it
    still confirms; when the event scan cannot finish they are left empty and
    ``event_scan_error`` says why. Raises ``ValueError`` for a withdraw queue
    of more than 1,000 entries.
    """
    return snapshot(ctx, lambda c, now: _read_v1(c, checksum(vault), now))


def _read_v1(ctx: Web3Context, vault: ChecksumAddress, now: Timestamp) -> VaultV1Info:
    contract = MorphoVaultContract(vault)
    head = _read_head(ctx, contract)
    pa_address = PUBLIC_ALLOCATOR_ADDRESSES.get(ctx.chain_id)
    public_allocator = (
        PublicAllocatorContract(checksum(pa_address)) if pa_address else None
    )
    markets = _read_markets(
        ctx,
        contract,
        MorphoReader(head.morpho.value),
        head.queue_length.value,
        public_allocator,
    )
    accrued = _accrue(ctx, markets, now)
    tokens = read_tokens(
        ctx,
        [head.asset.value] + [m.params.value.loan_token for m in markets],
        [m.params.value.collateral_token for m in markets],
    )
    logs, scan_error = vault_logs(ctx, contract.address, [SET_IS_ALLOCATOR])
    allocators = confirmed(
        ctx, contract, "isAllocator", logged_accounts(logs, SET_IS_ALLOCATOR)
    )
    flow_caps = _flow_caps(markets)
    asset = tokens[head.asset.value]
    return VaultV1Info(
        address=contract.address,
        name=head.name.value,
        symbol=head.symbol.value,
        asset_address=head.asset.value,
        asset_symbol=asset.symbol,
        asset_decimals=asset.decimals,
        total_assets=Amount(head.total_assets.value),
        fee_wad=head.fee.value,
        owner=head.owner.value,
        curator=optional_address(head.curator.value),
        guardian=optional_address(head.guardian.value),
        fee_recipient=optional_address(head.fee_recipient.value),
        allocators=allocators,
        allocations=[
            _allocation(m, a, tokens) for m, a in zip(markets, accrued, strict=True)
        ],
        public_allocator=_public_allocator(ctx, contract, public_allocator, flow_caps),
        public_allocator_flow_caps=flow_caps,
        event_scan_error=scan_error,
    )
