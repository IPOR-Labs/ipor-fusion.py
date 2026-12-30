"""The change of a Plasma Vault's balances between two blocks:
`fetch_vault_balance_diff` returns a `VaultBalanceDiff`, per market and for the
other parts of ``totalAssets``; `fetch_transaction_balance_diff` does so for the
block of one transaction.
"""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from eth_typing import ChecksumAddress

from ipor_fusion.chains import ensure_supported_chain
from ipor_fusion.core.access import resolve_access_manager
from ipor_fusion.core.context import Web3Context, check_canonical
from ipor_fusion.core.erc20 import ERC20
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.core.plasma_vault import PlasmaVault
from ipor_fusion.errors import LogScanError, TransactionNotFoundError
from ipor_fusion.types import (
    Amount,
    ChainId,
    Decimals,
    MarketId,
    PlasmaVaultAddress,
    Timestamp,
    TxHash,
    parse_tx_hash,
)
from ipor_fusion.vault_data import resolve_token_symbol
from ipor_fusion.vault_reads import (
    _add_rewards_manager_read,
    _rewards_manager_address,
    _rewards_manager_balance,
)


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
    from_block_timestamp: Timestamp
    to_block_timestamp: Timestamp
    asset: ChecksumAddress
    # "?" when it could not be read.
    asset_symbol: str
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
class TransactionBalanceDiff:
    """A vault's balances before and after the block of one transaction.

    ``diff`` covers the whole block, since a node serves no state between two
    transactions. ``other_transactions`` names the block's other transactions
    in which the vault emitted an event, in block order; their effect is mixed
    into ``diff``. Empty means that none was seen: a transaction can also
    change a balance with no event of the vault, for example by transferring
    the underlying to it. For a fresh block, a node behind the head can also
    answer with no logs, which goes undetected when the vault emitted no event
    in ``tx_hash`` itself.
    """

    tx_hash: TxHash
    diff: VaultBalanceDiff
    other_transactions: tuple[TxHash, ...]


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
    batch = Multicall3(ctx).batch()
    balance = _add_rewards_manager_read(batch, manager)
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
    `NotPlasmaVaultError` when the address holds another contract,
    `UnsupportedChainError` on a chain the tooling is not validated on, and
    `BlockNotFoundError` or the provider's own error when the node does not have
    one of the blocks.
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
    with ThreadPoolExecutor() as pool:
        decimals = pool.submit(asset.decimals().call, start)
        symbol = pool.submit(resolve_token_symbol, start, asset.address)
        timestamps = pool.map(lambda pinned: pinned.get_block()["timestamp"], contexts)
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
        from_timestamp, to_timestamp = timestamps
    rewards_before = before.rewards_manager_balance
    rewards_after = after.rewards_manager_balance
    return VaultBalanceDiff(
        vault=vault,
        chain_id=ctx.chain_id,
        from_block=from_block,
        to_block=to_block,
        from_block_timestamp=from_timestamp,
        to_block_timestamp=to_timestamp,
        asset=asset.address,
        asset_symbol=symbol.result() or "?",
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


def fetch_transaction_balance_diff(
    ctx: Web3Context, vault: PlasmaVaultAddress, tx_hash: TxHash
) -> TransactionBalanceDiff:
    """Diff the vault's balances over the block of ``tx_hash``, and name the
    block's other transactions in which the vault emitted an event.

    Neither the transaction's success nor its effect on the vault is checked:
    for a reverted or unrelated one, the diff shows only what the rest of the
    block did.

    Raises `TransactionNotFoundError` when the node has no receipt of the
    transaction (it is unknown, not mined yet or not indexed yet),
    `BlockNotCanonicalError` when a reorg replaced its block during the reads,
    `LogScanError` when the provider does not serve the block's logs or leaves
    out the transaction's own, and whatever `fetch_vault_balance_diff` raises:
    `ContractNotFoundError` for a transaction in the vault's deployment block.
    """
    receipt = ctx.rpc.get_transaction_receipt(tx_hash)
    if receipt is None:
        raise TransactionNotFoundError(
            f"the node has no receipt of transaction {tx_hash}: it is unknown,"
            " not mined yet or not indexed yet"
        )
    own_hash = parse_tx_hash(receipt["transactionHash"])
    block = receipt["blockNumber"]
    diff = fetch_vault_balance_diff(ctx, vault, from_block=block - 1, to_block=block)
    logs = ctx.get_logs(vault, [], from_block=block, to_block=block)
    hashes = dict.fromkeys(parse_tx_hash(log["transactionHash"]) for log in logs)
    # Must precede the check below, which would report a reorg as missing logs.
    check_canonical(ctx, block, receipt["blockHash"])
    # A node behind the head can answer with no logs instead of an error.
    emitted = any(log["address"] == vault for log in receipt["logs"])
    if emitted and own_hash not in hashes:
        raise LogScanError(
            f"the logs of block {block} lack those of transaction {own_hash}",
            address=vault,
            from_block=block,
            to_block=block,
        )
    return TransactionBalanceDiff(
        tx_hash=own_hash,
        diff=diff,
        other_transactions=tuple(other for other in hashes if other != own_hash),
    )
