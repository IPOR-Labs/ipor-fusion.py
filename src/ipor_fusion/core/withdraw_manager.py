from __future__ import annotations

import logging
from dataclasses import dataclass

from eth_abi import decode
from eth_typing import BlockNumber, ChecksumAddress
from hexbytes import HexBytes
from web3 import Web3
from web3.exceptions import ContractPanicError
from web3.types import LogReceipt, Timestamp

from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.contract import Call, ContractWrapper
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.types import Amount, Fee, Period, PlasmaVaultAddress, Shares

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PendingRequestsInfo:
    """Aggregated pending withdrawal requests across all accounts."""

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
    """On-chain validated withdrawal request for a single account."""

    account: ChecksumAddress
    shares: Shares
    end_withdraw_window_timestamp: Timestamp
    can_withdraw: bool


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
        """Return per-account validated withdrawal requests (active only), as of
        ``ctx.default_block`` (its timestamp included).

        Replays `WithdrawRequestUpdated` from ``from_block``, or from the
        WithdrawManager's creation when None."""
        current_timestamp = ctx.get_block()["timestamp"]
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

        checksummed = [Web3.to_checksum_address(account) for account in accounts]
        calls = [self.request_info(account) for account in checksummed]
        infos = Multicall3(ctx).try_aggregate(calls)
        results: list[AccountRequest] = []
        for account, call, req in zip(checksummed, calls, infos, strict=True):
            if req is None:
                # Re-run the failed read alone: a panic skips the account,
                # any other failure surfaces as it would unbatched.
                try:
                    req = call.call(ctx)
                except ContractPanicError:
                    logger.warning("ContractPanicError for account %s", account)
                    continue
            if req.end_withdraw_window_timestamp > current_timestamp:
                results.append(
                    AccountRequest(
                        account=account,
                        shares=Shares(req.shares),
                        end_withdraw_window_timestamp=req.end_withdraw_window_timestamp,
                        can_withdraw=req.can_withdraw,
                    )
                )

        return results

    def read_pending_requests_info(
        self,
        ctx: Web3Context,
        from_block: BlockNumber | None = None,
    ) -> PendingRequestsInfo:
        current_timestamp = ctx.get_block()["timestamp"]
        requests = self.read_pending_requests(ctx, from_block=from_block)
        total = sum(r.shares for r in requests)
        return PendingRequestsInfo(
            shares=Shares(total),
            timestamp=Timestamp(current_timestamp - 1),
        )

    def _get_withdraw_request_updated_events(
        self,
        ctx: Web3Context,
        from_block: BlockNumber | None = None,
    ) -> list[LogReceipt]:
        event_signature_hash = HexBytes(
            Web3.keccak(text="WithdrawRequestUpdated(address,uint256,uint32)")
        ).to_0x_hex()
        return list(
            ctx.get_logs(
                contract_address=self._address,
                topics=[event_signature_hash],
                from_block=from_block,
            )
        )
