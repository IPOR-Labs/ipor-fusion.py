"""Read-only checks for EVM/Core transfers and vault exits.

Transfer outcomes cover EVM-to-Core and Core-to-EVM only. Dex-to-dex sends and
orders need their own evidence, such as fills or the position precompile.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

from eth_typing import ChecksumAddress

from ipor_fusion.core import rpc_codec
from ipor_fusion.core.block_witness import (
    BLOCK_NUMBER_CHAINS,
    BlockWitness,
    WitnessLog,
)
from ipor_fusion.core.context import Web3Context, witness_batches
from ipor_fusion.core.erc20 import ERC20
from ipor_fusion.core.logs import block_number
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.core.plasma_vault import PlasmaVault
from ipor_fusion.errors import UnsupportedChainError
from ipor_fusion.fuses.hypercore import USDC_TOKEN_INDEX
from ipor_fusion.readers.hypercore import (
    HYPERCORE_PENDING_READERS,
    HyperCorePendingReader,
    HyperCoreReader,
)
from ipor_fusion.types import Amount, HyperCoreTokenIndex, PlasmaVaultAddress, Shares

TransferDirection = Literal["evm_to_core", "core_to_evm"]


class HyperCoreTransferStatus(StrEnum):
    NOT_ENQUEUED = "not_enqueued"
    PENDING = "pending"
    APPLIED = "applied"
    DROPPED = "dropped"
    IN_TRANSIT = "in_transit"
    INDETERMINATE = "indeterminate"
    SUPERSEDED = "superseded"


@dataclass(frozen=True, slots=True)
class HyperCoreTransferSnapshot:
    """One block's Core spot, vault ERC-20 and pending-action observations.

    ``block_number`` is the block the node answered from. Where it did not say
    (``block_witness.status`` is ``"not_checked"``), it is the block asked for;
    ``block_witness.block`` always is."""

    block_number: int
    vault: PlasmaVaultAddress
    token_index: HyperCoreTokenIndex
    evm_token: ChecksumAddress
    action_nonce: int
    pending: bool
    settled: bool
    core_user_exists: bool
    core_total_wei: int
    core_hold_wei: int
    evm_balance: Amount
    # None for a hand-built snapshot.
    block_witness: BlockWitness | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class HyperCoreTransferOutcome:
    """Observed transfer result after one pending window.

    ``DROPPED`` means no Core credit or account activation for an EVM deposit,
    or neither a Core debit nor EVM credit for a Core withdrawal.
    ``IN_TRANSIT`` means Core was debited but EVM was not credited yet. These
    are inferences, valid only without concurrent Core or ERC-20 movements.
    """

    status: HyperCoreTransferStatus
    direction: TransferDirection
    before: HyperCoreTransferSnapshot
    after: HyperCoreTransferSnapshot

    @property
    def core_delta_wei(self) -> int:
        return self.after.core_total_wei - self.before.core_total_wei

    @property
    def evm_delta_units(self) -> int:
        return self.after.evm_balance - self.before.evm_balance

    @property
    def account_activated(self) -> bool:
        return not self.before.core_user_exists and self.after.core_user_exists


@dataclass(frozen=True, slots=True)
class HyperCoreEvmExitCeiling:
    """Upper bound from idle underlying and this holder's shares.

    Roles, redemption locks, request reservations, fees and share rounding can
    lower the amount an actual ``withdraw`` will pay. Simulate the call before
    sending. Core holdings count in ``totalAssets`` but are not idle ERC-20.
    """

    shares: Shares
    share_assets: Amount
    idle_underlying: Amount
    upper_bound_assets: Amount


def _pinned_context(ctx: Web3Context) -> tuple[Web3Context, int]:
    """``ctx`` pinned to the block it names, and that block's number.

    A tag is resolved once and read by number, so every batch sees one block. A
    hash is read by identity: after a reorganization its height names another
    block. ``pending`` reads the latest mined block.
    """
    named = ctx.default_block
    if named == "pending":
        named = "latest"
    number = block_number(ctx.rpc, named)
    by_hash = rpc_codec.is_block_hash(rpc_codec.encode_block(named))
    return ctx.at_block(named if by_hash else number), number


def read_hypercore_transfer_snapshot(
    ctx: Web3Context,
    vault: PlasmaVaultAddress,
    evm_token: ChecksumAddress,
    *,
    token_index: HyperCoreTokenIndex = USDC_TOKEN_INDEX,
    pending_reader: ChecksumAddress | None = None,
) -> HyperCoreTransferSnapshot:
    """Pin the block ``ctx`` names and batch the observations needed
    before/after a transfer. A context pinned to a hash is read by the hash,
    ``pending`` as the latest mined block. ``block_number`` is the block the
    batch ran in, which a node without that block's state answers differently
    from the one asked for (see `HyperCoreTransferSnapshot`).

    Capture ``before`` before the EVM transaction. Once the pending window has
    settled, capture ``after`` and pass both to
    :func:`compare_hypercore_transfer`. This does not send a transaction.
    """
    pinned, block = _pinned_context(ctx)
    pending_reader = pending_reader or HYPERCORE_PENDING_READERS.get(ctx.chain_id)
    if pending_reader is None:
        raise UnsupportedChainError(
            f"no HyperCorePendingReader known for chain {ctx.chain_id}"
        )
    reader = HyperCoreReader()
    log = (
        WitnessLog("number", block, block)
        if ctx.chain_id in BLOCK_NUMBER_CHAINS
        else None
    )
    pinned = pinned.at_block(pinned.default_block)
    witness_batches(pinned, log)
    batch = Multicall3(pinned).batch()
    exists = batch.add(reader.core_user_exists(vault))
    spot_read = batch.add(reader.spot_balance(vault, token_index))
    evm_balance = batch.add(ERC20(evm_token).balance_of(vault))
    pending_read = batch.add(
        HyperCorePendingReader(vault, pending_reader).pending_state()
    )
    batch.run()
    spot, pending = spot_read.value, pending_read.value
    witness = log.report() if log else None
    answered = witness.lowest if witness else None
    return HyperCoreTransferSnapshot(
        block_number=block if answered is None else answered,
        block_witness=witness,
        vault=vault,
        token_index=token_index,
        evm_token=evm_token,
        action_nonce=pending.action_nonce,
        pending=pending.pending,
        settled=pending.settled,
        core_user_exists=exists.value,
        core_total_wei=spot.total,
        core_hold_wei=spot.hold,
        evm_balance=evm_balance.value,
    )


def compare_hypercore_transfer(
    before: HyperCoreTransferSnapshot,
    after: HyperCoreTransferSnapshot,
    direction: TransferDirection,
) -> HyperCoreTransferOutcome:
    """Classify a single transfer from its pending nonce and observed balances.

    The destination change is the proof of application. If the pending action
    settled but the destination did not change, report a probable drop; for a
    first deposit, creation of the Core account also proves application even
    when the activation fee consumes the entire amount. While the Core L1
    block is unreadable the reader reports the action pending, so the
    transfer compares as ``PENDING``.
    """
    if (before.vault, before.token_index, before.evm_token) != (
        after.vault,
        after.token_index,
        after.evm_token,
    ):
        raise ValueError("transfer snapshots must observe the same vault and token")
    if after.block_number <= before.block_number:
        raise ValueError("after snapshot must be from a later block")
    if before.pending:
        raise ValueError("before snapshot must precede an action")
    if direction not in ("evm_to_core", "core_to_evm"):
        raise ValueError(f"unsupported transfer direction: {direction}")

    status = _pending_status(before, after)
    if status is None:
        status = (
            _evm_to_core_status(before, after)
            if direction == "evm_to_core"
            else _core_to_evm_status(before, after)
        )
    return HyperCoreTransferOutcome(status, direction, before, after)


def _pending_status(
    before: HyperCoreTransferSnapshot, after: HyperCoreTransferSnapshot
) -> HyperCoreTransferStatus | None:
    if after.action_nonce < before.action_nonce:
        return HyperCoreTransferStatus.INDETERMINATE
    if after.action_nonce == before.action_nonce:
        return HyperCoreTransferStatus.NOT_ENQUEUED
    if after.action_nonce > before.action_nonce + 1:
        return HyperCoreTransferStatus.SUPERSEDED
    if after.pending:
        return HyperCoreTransferStatus.PENDING
    if not after.settled:
        return HyperCoreTransferStatus.INDETERMINATE
    return None


def _evm_to_core_status(
    before: HyperCoreTransferSnapshot, after: HyperCoreTransferSnapshot
) -> HyperCoreTransferStatus:
    if after.core_total_wei > before.core_total_wei or (
        not before.core_user_exists and after.core_user_exists
    ):
        return HyperCoreTransferStatus.APPLIED
    if (
        after.core_total_wei == before.core_total_wei
        and after.core_user_exists == before.core_user_exists
    ):
        return HyperCoreTransferStatus.DROPPED
    return HyperCoreTransferStatus.INDETERMINATE


def _core_to_evm_status(
    before: HyperCoreTransferSnapshot, after: HyperCoreTransferSnapshot
) -> HyperCoreTransferStatus:
    if after.evm_balance > before.evm_balance:
        return HyperCoreTransferStatus.APPLIED
    if (
        after.evm_balance == before.evm_balance
        and after.core_total_wei < before.core_total_wei
    ):
        return HyperCoreTransferStatus.IN_TRANSIT
    if (
        after.evm_balance == before.evm_balance
        and after.core_total_wei == before.core_total_wei
    ):
        return HyperCoreTransferStatus.DROPPED
    return HyperCoreTransferStatus.INDETERMINATE


def read_hypercore_transfer_outcome(
    ctx: Web3Context,
    before: HyperCoreTransferSnapshot,
    direction: TransferDirection,
    *,
    pending_reader: ChecksumAddress | None = None,
) -> HyperCoreTransferOutcome:
    """Take an after snapshot and classify one Core/EVM transfer."""
    after = read_hypercore_transfer_snapshot(
        ctx,
        before.vault,
        before.evm_token,
        token_index=before.token_index,
        pending_reader=pending_reader,
    )
    return compare_hypercore_transfer(before, after, direction)


def read_hypercore_evm_exit_ceiling(
    ctx: Web3Context, vault: PlasmaVaultAddress, holder: ChecksumAddress
) -> HyperCoreEvmExitCeiling:
    """Read the holder's upper bound for an immediate EVM underlying exit.

    This uses idle ERC-20 only and is a ceiling, not an executable quote.
    """
    pinned, _ = _pinned_context(ctx)
    pv = PlasmaVault(vault)
    batch = Multicall3(pinned).batch()
    shares_read = batch.add(pv.balance_of(holder))
    asset = batch.add(pv.underlying_asset_address())
    batch.run()
    shares = shares_read.value
    share_assets, idle = Multicall3(pinned).aggregate(
        [pv.convert_to_assets(shares), ERC20(asset.value).balance_of(vault)]
    )
    return HyperCoreEvmExitCeiling(
        shares=shares,
        share_assets=share_assets,
        idle_underlying=idle,
        upper_bound_assets=Amount(min(share_assets, idle)),
    )
