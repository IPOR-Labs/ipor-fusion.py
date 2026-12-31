"""A vault's fee configuration (vault fee data plus the FeeManager hop) and its
WithdrawManager snapshot."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import partial

from eth_abi.exceptions import DecodingError
from eth_typing import ChecksumAddress

from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.fee_manager import (
    FeeAccount,
    FeeManager,
    HighWaterMarkPerformanceFee,
    RecipientFee,
)
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.core.plasma_vault import PlasmaVault
from ipor_fusion.core.withdraw_manager import AccountRequest, WithdrawManager
from ipor_fusion.errors import ContractRevertError, EmptyCallResultError
from ipor_fusion.redaction import redact_provider_urls
from ipor_fusion.types import ZERO_ADDRESS, Amount, Fee, Period, Shares, Timestamp
from ipor_fusion.vault_reads import _ROLE_SCAN_ERRORS, _reported_call, _scan_or_none

_logger = logging.getLogger(__name__)


@dataclass
class FeeData:
    """Vault fee configuration: vault-level fee data plus FeeManager state.

    Every field is optional because each degrades independently: a vault may
    have no fee account configured (no FeeManager at all), and FeeManagers
    predating the deposit fee / high-water mark revert on those getters.
    Scales differ per source, so every field names its own: `*_bps` is basis
    points (10000 = 100%), `*_wad` is WAD (1e18 = 100%). Pair each with the
    matching converter — `_bps_to_percent` / `_wad_to_percent` — and a
    mismatch reads wrong at the call site.

    `*_vault_bps` and `*_manager_bps` are the SAME fee read from two places:
    the vault charges the former, the FeeManager believes it configured the
    latter. They agree in a healthy deployment; a difference means the two
    configurations have drifted.
    """

    performance_fee_vault_bps: Fee | None = None
    management_fee_vault_bps: Fee | None = None
    management_fee_last_update: Timestamp | None = None
    unrealized_management_fee: Amount | None = None
    fee_manager: ChecksumAddress | None = None
    ipor_dao_fee_recipient: ChecksumAddress | None = None
    deposit_fee_wad: Fee | None = None
    performance_fee_manager_bps: Fee | None = None
    management_fee_manager_bps: Fee | None = None
    performance_fee_recipients: list[RecipientFee] | None = None
    management_fee_recipients: list[RecipientFee] | None = None
    high_water_mark: HighWaterMarkPerformanceFee | None = None
    # Divides `high_water_mark.high_water_mark` into raw asset units per whole
    # share; 1 on a FeeManager that stores the mark unscaled.
    high_water_mark_scale: int = 1


@dataclass
class WithdrawManagerData:
    """On-chain state snapshot from the WithdrawManager contract."""

    withdraw_window: Period
    # None (not 0) when the getter failed: a zero fee and an unreadable fee
    # are different facts, and the fees section reports both.
    request_fee: Fee | None
    withdraw_fee: Fee | None
    shares_to_release: Shares
    last_release_funds_timestamp: Timestamp
    # None, not read: the WithdrawRequestUpdated scan or its reads failed, or
    # the scan was left out (fetch_vault_data(event_scans=False)).
    pending_requests: list[AccountRequest] | None
    # convertToAssets of shares_to_release at the snapshot block; None when
    # the read failed (or there is nothing to release: 0).
    shares_to_release_assets: Amount | None = None
    # convertToAssets of each pending request's shares, by account; a failed
    # read is None.
    pending_request_assets: dict[ChecksumAddress, Amount | None] = field(
        default_factory=dict
    )


def _fetch_withdraw_manager(
    ctx: Web3Context, plasma_vault: PlasmaVault, failed: list[str], *, scan: bool = True
) -> tuple[ChecksumAddress | None, WithdrawManagerData | None]:
    """Resolve the vault's WithdrawManager and snapshot its state. A value kept
    as 0 because its getter failed is added to ``failed``, and so is
    ``withdraw_manager`` when the address itself could not be read: None then
    does not mean that the vault has none. Without ``scan`` the pending
    requests are not read."""
    try:
        address = plasma_vault.read_withdraw_manager_address(ctx)
    except _ROLE_SCAN_ERRORS as exc:
        _logger.debug(
            "WithdrawManager unavailable: %s: %s",
            type(exc).__name__,
            redact_provider_urls(str(exc)),
        )
        failed.append("withdraw_manager")
        return None, None
    if not address:
        return None, None
    wm = WithdrawManager(address)
    batch = Multicall3(ctx).batch()
    window = batch.try_add(wm.get_withdraw_window())
    request_fee = batch.try_add(wm.get_request_fee())
    withdraw_fee = batch.try_add(wm.get_withdraw_fee())
    shares = batch.try_add(wm.get_shares_to_release())
    last_ts = batch.try_add(wm.get_last_release_funds_timestamp())
    batch.run()
    failed.extend(
        name
        for name, read in (
            ("withdraw_window", window),
            ("shares_to_release", shares),
            ("last_release_funds_timestamp", last_ts),
        )
        if read.value is None
    )
    pending = _scan_or_none(partial(wm.read_pending_requests, ctx)) if scan else None
    to_release = shares.value or Shares(0)
    assets = Multicall3(ctx).batch()
    release_assets = assets.try_add(plasma_vault.convert_to_assets(to_release))
    request_assets = [
        (req.account, assets.try_add(plasma_vault.convert_to_assets(req.shares)))
        for req in pending or []
    ]
    assets.run()
    return address, WithdrawManagerData(
        withdraw_window=window.value or Period(0),
        request_fee=request_fee.value,
        withdraw_fee=withdraw_fee.value,
        shares_to_release=to_release,
        last_release_funds_timestamp=last_ts.value or Timestamp(0),
        pending_requests=pending,
        shares_to_release_assets=release_assets.value,
        pending_request_assets={
            account: value.value for account, value in request_assets
        },
    )


def _fetch_fee_manager_address(
    ctx: Web3Context, fee_account: ChecksumAddress, failed: list[str]
) -> ChecksumAddress | None:
    """Resolve FeeAccount.FEE_MANAGER(); None when it is not a FeeAccount, or,
    with ``fee_manager`` added to ``failed``, when the node did not answer.

    The fee account reported by a vault is not guaranteed to be a FeeAccount
    contract — older deployments can name a plain recipient address. An EOA
    answers eth_call with empty data (`EmptyCallResultError`) instead of
    reverting; data too short to decode is treated the same.
    """

    def read() -> ChecksumAddress | None:
        try:
            return FeeAccount(fee_account).fee_manager().call(ctx)
        except (ContractRevertError, EmptyCallResultError, DecodingError):
            return ZERO_ADDRESS

    return _reported_call(read, "fee_manager", failed)


def _fetch_fee_data(
    ctx: Web3Context, plasma_vault: PlasmaVault, failed: list[str]
) -> FeeData:
    """Fetch the vault's fee configuration, including the FeeManager hop.

    Three dependent round trips: vault-level fee data, then
    FeeAccount.FEE_MANAGER() to discover the FeeManager, then the FeeManager
    getters. Nothing raises on a revert — every read degrades to ``None``, so
    vaults without a fee account and FeeManagers predating the deposit fee or
    high-water mark still produce a usable snapshot. A FeeManager the node did
    not name is added to ``failed``.
    """
    batch = Multicall3(ctx).batch()
    perf_read = batch.try_add(plasma_vault.get_performance_fee_data())
    mgmt_read = batch.try_add(plasma_vault.get_management_fee_data())
    unrealized = batch.try_add(plasma_vault.get_unrealized_management_fee())
    batch.run()
    perf, mgmt = perf_read.value, mgmt_read.value
    result = FeeData(
        performance_fee_vault_bps=perf.fee_in_percentage if perf else None,
        management_fee_vault_bps=mgmt.fee_in_percentage if mgmt else None,
        management_fee_last_update=mgmt.last_update_timestamp if mgmt else None,
        unrealized_management_fee=unrealized.value,
    )

    # A FeeManager deploys two separate escrow accounts (performance and
    # management) but is itself the FEE_MANAGER of both, so either hop
    # resolves to the same address; take whichever is configured.
    fee_account = next(
        (
            data.fee_account
            for data in (perf, mgmt)
            if data is not None and data.fee_account != ZERO_ADDRESS
        ),
        None,
    )
    if fee_account is None:
        return result

    fee_manager_addr = _fetch_fee_manager_address(ctx, fee_account, failed)
    if not fee_manager_addr or fee_manager_addr == ZERO_ADDRESS:
        return result
    result.fee_manager = fee_manager_addr

    fee_manager = FeeManager(fee_manager_addr)
    batch = Multicall3(ctx).batch()
    deposit_fee = batch.try_add(fee_manager.get_deposit_fee())
    performance_fee = batch.try_add(fee_manager.get_total_performance_fee())
    management_fee = batch.try_add(fee_manager.get_total_management_fee())
    performance_recipients = batch.try_add(fee_manager.get_performance_fee_recipients())
    management_recipients = batch.try_add(fee_manager.get_management_fee_recipients())
    dao_recipient = batch.try_add(fee_manager.get_ipor_dao_fee_recipient_address())
    high_water_mark = batch.try_add(
        fee_manager.get_plasma_vault_high_water_mark_performance_fee()
    )
    high_water_mark_scale = batch.try_add(fee_manager.high_water_mark_scale())
    batch.run()
    result.deposit_fee_wad = deposit_fee.value
    result.performance_fee_manager_bps = performance_fee.value
    result.management_fee_manager_bps = management_fee.value
    result.performance_fee_recipients = performance_recipients.value
    result.management_fee_recipients = management_recipients.value
    result.ipor_dao_fee_recipient = dao_recipient.value
    result.high_water_mark = high_water_mark.value
    result.high_water_mark_scale = high_water_mark_scale.value or 1
    return result
