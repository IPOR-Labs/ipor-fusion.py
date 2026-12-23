"""The change of a Plasma Vault's balances between two blocks:
`fetch_vault_balance_diff` returns a `VaultBalanceDiff`, per market and for the
other parts of ``totalAssets``.
"""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from web3.types import ChecksumAddress

from ipor_fusion.chains import ensure_supported_chain
from ipor_fusion.core.access import resolve_access_manager
from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.erc20 import ERC20
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.core.plasma_vault import PlasmaVault
from ipor_fusion.core.rewards_manager import RewardsManager
from ipor_fusion.types import (
    Amount,
    ChainId,
    Decimals,
    MarketId,
    PlasmaVaultAddress,
)
from ipor_fusion.vault_reads import _rewards_manager_address, _rewards_manager_balance


@dataclass(frozen=True)
class BalanceChange:
    """One balance at both ends of a block range, in raw units of the vault's
    underlying asset."""

    before: Amount
    after: Amount

    @property
    def delta(self) -> int:
        """``after - before``; negative when the balance fell."""
        return self.after - self.before


@dataclass(frozen=True)
class VaultBalanceDiff:
    """A vault's balances at the end of ``from_block`` and of ``to_block``.

    ``markets`` holds `PlasmaVault.total_assets_in_market`, the balance the
    vault *stores*. The vault refreshes it only for the markets an operation
    touches and their dependencies, so a delta mixes the funds moved with the
    interest and price changes since that market's previous refresh, and a
    market nobody refreshed shows no change whatever its position earned.

    Every transaction in blocks ``from_block + 1`` to ``to_block`` contributes.
    ``total_assets`` is read from the vault, not summed: its change can differ
    from the sum of the others, for example on a vault that subtracts the
    unrealized management fee.
    """

    vault: PlasmaVaultAddress
    chain_id: ChainId
    from_block: int
    to_block: int
    asset: ChecksumAddress
    asset_decimals: Decimals
    # Every market with a balance fuse at either block, unchanged ones included.
    markets: dict[MarketId, BalanceChange]
    # The underlying held directly on the vault.
    underlying_balance_on_vault: BalanceChange
    # RewardsClaimManager.balanceOf(), 0 without a manager; None when it could
    # not be read at one of the blocks.
    rewards_manager_balance: BalanceChange | None
    total_assets: BalanceChange


@dataclass(frozen=True)
class _Balances:
    """The vault's balances at one block."""

    markets: dict[MarketId, Amount]
    underlying_balance_on_vault: Amount
    rewards_manager_balance: Amount | None
    total_assets: Amount


def _read_balances(
    ctx: Web3Context,
    vault: PlasmaVault,
    asset: ERC20,
    market_ids: Sequence[MarketId],
) -> _Balances:
    batch = Multicall3(ctx).batch()
    markets = {mid: batch.add(vault.total_assets_in_market(mid)) for mid in market_ids}
    idle = batch.add(asset.balance_of(vault.address))
    total_assets = batch.add(vault.total_assets())
    manager = batch.try_add(vault.get_rewards_claim_manager_address())
    legacy_manager = batch.try_add(vault.get_rewards_manager_address())
    batch.run()
    return _Balances(
        markets={mid: balance.value for mid, balance in markets.items()},
        underlying_balance_on_vault=idle.value,
        rewards_manager_balance=_read_rewards_balance(
            ctx, _rewards_manager_address(manager.value, legacy_manager.value)
        ),
        total_assets=total_assets.value,
    )


def _read_rewards_balance(
    ctx: Web3Context, manager: ChecksumAddress | None
) -> Amount | None:
    if manager is None or int(manager, 16) == 0:
        return _rewards_manager_balance(manager, None)
    batch = Multicall3(ctx).batch()
    balance = batch.try_add(RewardsManager(manager).balance_of())
    batch.run()
    return _rewards_manager_balance(manager, balance)


def fetch_vault_balance_diff(
    ctx: Web3Context,
    vault: PlasmaVaultAddress,
    *,
    from_block: int,
    to_block: int,
) -> VaultBalanceDiff:
    """Read the vault's balances at the end of ``from_block`` and of
    ``to_block`` and pair them; see `VaultBalanceDiff` for what a change means.
    For the effect of one block, pass the block before it as ``from_block``.

    Reads run on copies of ``ctx`` pinned to each block, so its provider has to
    serve state that old (an archive node, except for recent blocks).

    Raises ``ValueError`` unless ``0 <= from_block < to_block``,
    `ContractNotFoundError` when the vault is not deployed at ``from_block``,
    `NotPlasmaVaultError` when the address holds another contract and
    `UnsupportedChainError` on a chain the tooling is not validated on.
    """
    if not 0 <= from_block < to_block:
        raise ValueError(
            f"from_block {from_block}, to_block {to_block}: expected"
            " 0 <= from_block < to_block"
        )
    ensure_supported_chain(ctx.chain_id)
    contexts = (ctx.at_block(from_block), ctx.at_block(to_block))
    start = contexts[0]
    resolve_access_manager(start, vault)
    plasma_vault = PlasmaVault(vault)
    asset = ERC20(plasma_vault.underlying_asset_address().call(start))
    with ThreadPoolExecutor(len(contexts)) as pool:
        decimals = pool.submit(asset.decimals().call, start)
        fuses = list(pool.map(plasma_vault.read_balance_fuses, contexts))
        # The union, read at both blocks: a market whose balance fuse was added
        # or removed in between still has a stored balance at the other block.
        market_ids = list(
            dict.fromkeys(bf.market_id for block_fuses in fuses for bf in block_fuses)
        )
        before, after = pool.map(
            lambda pinned: _read_balances(pinned, plasma_vault, asset, market_ids),
            contexts,
        )
    rewards_before = before.rewards_manager_balance
    rewards_after = after.rewards_manager_balance
    return VaultBalanceDiff(
        vault=vault,
        chain_id=ctx.chain_id,
        from_block=from_block,
        to_block=to_block,
        asset=asset.address,
        asset_decimals=decimals.result(),
        markets={
            mid: BalanceChange(before.markets[mid], after.markets[mid])
            for mid in market_ids
        },
        underlying_balance_on_vault=BalanceChange(
            before.underlying_balance_on_vault, after.underlying_balance_on_vault
        ),
        rewards_manager_balance=BalanceChange(rewards_before, rewards_after)
        if rewards_before is not None and rewards_after is not None
        else None,
        total_assets=BalanceChange(before.total_assets, after.total_assets),
    )
