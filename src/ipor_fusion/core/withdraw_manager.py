from __future__ import annotations

import logging
from dataclasses import dataclass

from eth_abi import decode
from eth_typing import BlockNumber, ChecksumAddress
from eth_utils import keccak, to_checksum_address
from hexbytes import HexBytes

from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.contract import Call, ContractWrapper
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.core.plasma_vault import PlasmaVault
from ipor_fusion.core.rpc_types import RpcLog
from ipor_fusion.errors import PanicRevertError
from ipor_fusion.types import Amount, Fee, Period, PlasmaVaultAddress, Shares, Timestamp

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PendingRequestsInfo:
    """What a release needs, across all accounts: both fields describe one set
    of requests, those `releaseFunds` at ``timestamp`` covers.

    ``shares`` is the sum of the active requests that started before
    ``timestamp``, one second before the block that was read. Requests filed
    later, or starting later because of a redemption lock, wait for a next
    call. One whose window ends at that block's timestamp counts as expired: a
    release in a later second could not serve it. Where the manager applies
    request caps, a request counts up to its cap: an account that sent its
    shares away cannot redeem the rest."""

    shares: Shares
    timestamp: Timestamp


@dataclass(slots=True)
class WithdrawRequestInfo:
    """Snapshot of a pending withdrawal request for a single account."""

    shares: Shares
    end_withdraw_window_timestamp: Timestamp
    can_withdraw: bool
    withdraw_window_in_seconds: Period


@dataclass(slots=True)
class AccountRequest:
    """On-chain validated withdrawal request for a single account. ``shares`` is
    the amount requested; a request cap (`PlasmaVault.get_request_cap`) may let
    the account redeem less."""

    account: ChecksumAddress
    shares: Shares
    end_withdraw_window_timestamp: Timestamp
    can_withdraw: bool


def _plasma_vault_address(value: str) -> PlasmaVaultAddress:
    return PlasmaVaultAddress(to_checksum_address(value))


def _withdraw_request_info_decoder(
    value: tuple[int, int, bool, int],
) -> WithdrawRequestInfo:
    amount, end_withdraw_window_timestamp, can_withdraw, withdraw_window_in_seconds = (
        value
    )
    return WithdrawRequestInfo(
        shares=Shares(amount),
        end_withdraw_window_timestamp=Timestamp(end_withdraw_window_timestamp),
        can_withdraw=can_withdraw,
        withdraw_window_in_seconds=Period(withdraw_window_in_seconds),
    )


class WithdrawManager(ContractWrapper):
    """Handles time-windowed withdrawal requests and fund releases."""

    def request(self, to_withdraw: Amount) -> Call[None]:
        """Scheduled exit by asset amount, on older WithdrawManagers only:
        ``request(uint256)`` left the contract on 2025-02-17, so the call
        reverts on current ones. Use `request_shares`, which takes shares."""
        return self._write("request(uint256)", to_withdraw)

    def request_shares(self, shares: Shares) -> Call[None]:
        """Scheduled exit by share amount. Answered by WithdrawManagers from
        contract sources of 2025-02-17 and later; older ones have `request`."""
        return self._write("requestShares(uint256)", shares)

    def update_withdraw_window(self, window: Period) -> Call[None]:
        return self._write("updateWithdrawWindow(uint256)", window)

    def update_withdraw_fee(self, fee: Fee) -> Call[None]:
        """The instant-exit fee, WAD (``10**18`` is 100%, above it reverts)."""
        return self._write("updateWithdrawFee(uint256)", fee)

    def update_request_fee(self, fee: Fee) -> Call[None]:
        """The scheduled-exit fee charged on `request_shares`, WAD (``10**18``
        is 100%, above it reverts)."""
        return self._write("updateRequestFee(uint256)", fee)

    def update_plasma_vault_address(self, vault: PlasmaVaultAddress) -> Call[None]:
        return self._write("updatePlasmaVaultAddress(address)", vault)

    def release_funds(
        self,
        timestamp: Timestamp | None = None,
        shares: Shares | None = None,
        *,
        expected_shares_to_release: Shares | None = None,
    ) -> Call[None]:
        """Release requests filed before ``timestamp`` for withdrawal (ALPHA_ROLE).

        ``shares`` replaces the reserve left from earlier releases. With
        ``expected_shares_to_release``, the `get_shares_to_release` value the
        caller sized ``shares`` from (zero included), the call reverts with
        ``WithdrawManagerSharesToReleaseChanged`` if the reserve differs when
        it lands, so shares are not reserved twice. It needs ``timestamp`` and
        ``shares``. Only WithdrawManagers from contract sources of 2026-11-19
        or later have this form; on older ones it reverts.

        Without ``shares`` the call reverts on current WithdrawManagers:
        ``releaseFunds()`` left the contract on 2024-11-25 and
        ``releaseFunds(uint256)`` on 2025-01-29. WithdrawManagers from sources
        between 2025-01-29 and 2025-02-17 read ``shares`` as an amount of the
        underlying asset, under the same selector.
        """
        if expected_shares_to_release is not None:
            if timestamp is None or shares is None:
                raise ValueError(
                    "timestamp and shares are required when "
                    "expected_shares_to_release is provided"
                )
            return self._write(
                "releaseFunds(uint256,uint256,uint256)",
                timestamp,
                shares,
                expected_shares_to_release,
            )
        if shares is not None:
            if timestamp is None:
                raise ValueError("timestamp is required when shares is provided")
            return self._write("releaseFunds(uint256,uint256)", timestamp, shares)
        if timestamp is not None:
            return self._write("releaseFunds(uint256)", timestamp)
        return self._write("releaseFunds()")

    def get_withdraw_window(self) -> Call[Period]:
        return self._view(
            "getWithdrawWindow()", output_types=["uint256"], decoder=Period
        )

    def get_last_release_funds_timestamp(self) -> Call[Timestamp]:
        return self._view("getLastReleaseFundsTimestamp()", output_types=["uint256"])

    def get_shares_to_release(self) -> Call[Shares]:
        return self._view(
            "getSharesToRelease()", output_types=["uint256"], decoder=Shares
        )

    def get_request_fee(self) -> Call[Fee]:
        return self._view("getRequestFee()", output_types=["uint256"], decoder=Fee)

    def get_withdraw_fee(self) -> Call[Fee]:
        return self._view("getWithdrawFee()", output_types=["uint256"], decoder=Fee)

    def get_plasma_vault_address(self) -> Call[PlasmaVaultAddress]:
        return self._view(
            "getPlasmaVaultAddress()",
            output_types=["address"],
            decoder=_plasma_vault_address,
        )

    def vault_keeps_request_caps(self) -> Call[bool]:
        """Whether a request redeems at most `PlasmaVault.get_request_cap`.
        Reverts on WithdrawManagers from contract sources before 2026-11-19,
        which apply no cap."""
        return self._view("vaultKeepsRequestCaps()", output_types=["bool"])

    def request_info(self, account: ChecksumAddress) -> Call[WithdrawRequestInfo]:
        return self._view(
            "requestInfo(address)",
            account,
            output_types=["uint256", "uint256", "bool", "uint256"],
            decoder=_withdraw_request_info_decoder,
        )

    # ── Composite reads on ``ctx``: event aggregation + request_info reads ──

    def read_pending_requests(
        self,
        ctx: Web3Context,
        from_block: BlockNumber | None = None,
    ) -> list[AccountRequest]:
        """Return per-account validated withdrawal requests (active only), all of
        them, as of one block: ``ctx.default_block`` resolved once to its
        number (``pending`` reads the latest mined block).

        Replays `WithdrawRequestUpdated` from ``from_block``, or from the
        WithdrawManager's creation when None."""
        _, _, requests = self._read_active_requests(ctx, from_block)
        return [request for request, _ in requests]

    def read_pending_requests_info(
        self,
        ctx: Web3Context,
        from_block: BlockNumber | None = None,
    ) -> PendingRequestsInfo:
        """The ``shares`` and ``timestamp`` to release the pending requests
        with, valid from the next block on; see `PendingRequestsInfo`."""
        ctx, block_timestamp, requests = self._read_active_requests(ctx, from_block)
        # The contract needs a timestamp below the releasing block's, and the
        # next block may repeat this block's timestamp.
        release_at = block_timestamp - 1
        # As `_canWithdrawFromRequest`: the start is derived from the current
        # window, and a window longer than the end never releases.
        covered = [
            request
            for request, window in requests
            if window <= request.end_withdraw_window_timestamp
            and request.end_withdraw_window_timestamp - window < release_at
        ]
        return PendingRequestsInfo(
            shares=Shares(sum(self._read_redeemable_shares(ctx, covered))),
            timestamp=Timestamp(release_at),
        )

    def _read_redeemable_shares(
        self, ctx: Web3Context, requests: list[AccountRequest]
    ) -> list[Shares]:
        """The shares of each request, up to its cap where the manager applies one."""
        shares = [request.shares for request in requests]
        if not requests:
            return shares
        batch = Multicall3(ctx).batch()
        keeps_caps = batch.try_add(self.vault_keeps_request_caps())
        batch.run()
        if not keeps_caps.value:
            return shares
        vault = PlasmaVault(self.get_plasma_vault_address().call(ctx))
        caps = Multicall3(ctx).aggregate(
            [vault.get_request_cap(request.account) for request in requests]
        )
        return [min(pair) for pair in zip(shares, caps, strict=True)]

    def _read_active_requests(
        self,
        ctx: Web3Context,
        from_block: BlockNumber | None,
    ) -> tuple[Web3Context, Timestamp, list[tuple[AccountRequest, Period]]]:
        """The context pinned to the read block, the block's timestamp and every
        unexpired request with its withdraw window."""
        block = ctx.get_block("latest" if ctx.default_block == "pending" else None)
        ctx = ctx.at_block(block["number"])
        current_timestamp = block["timestamp"]
        events = self._get_withdraw_request_updated_events(ctx, from_block=from_block)

        accounts: list[str] = []
        for event in events:
            (account, amount, end_withdraw_window) = decode(
                ["address", "uint256", "uint32"], event["data"]
            )
            if (
                end_withdraw_window > current_timestamp
                and amount != 0
                and account not in accounts
            ):
                accounts.append(account)

        checksummed = [to_checksum_address(account) for account in accounts]
        calls = [self.request_info(account) for account in checksummed]
        infos = Multicall3(ctx).try_aggregate(calls)
        results: list[tuple[AccountRequest, Period]] = []
        for account, call, req in zip(checksummed, calls, infos, strict=True):
            if req is None:
                # Re-run the failed read alone: a panic skips the account,
                # any other failure surfaces as it would unbatched.
                try:
                    req = call.call(ctx)
                except PanicRevertError:
                    logger.warning("PanicRevertError for account %s", account)
                    continue
            if req.end_withdraw_window_timestamp > current_timestamp:
                request = AccountRequest(
                    account=account,
                    shares=Shares(req.shares),
                    end_withdraw_window_timestamp=req.end_withdraw_window_timestamp,
                    can_withdraw=req.can_withdraw,
                )
                results.append((request, req.withdraw_window_in_seconds))

        return ctx, current_timestamp, results

    def _get_withdraw_request_updated_events(
        self,
        ctx: Web3Context,
        from_block: BlockNumber | None = None,
    ) -> list[RpcLog]:
        event_signature_hash = HexBytes(
            keccak(text="WithdrawRequestUpdated(address,uint256,uint32)")
        ).to_0x_hex()
        return list(
            ctx.get_logs(
                contract_address=self._address,
                topics=[event_signature_hash],
                from_block=from_block,
            )
        )
