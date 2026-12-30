"""Error envelopes the vault fetchers' optional data degrades through, and the
rule that turns the rewards manager reads into its balance."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TypeVar

import requests
from eth_typing import ChecksumAddress

from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.contract import Call
from ipor_fusion.core.multicall import BatchValue, Multicall3Batch
from ipor_fusion.core.rewards_manager import RewardsManager
from ipor_fusion.errors import (
    EmptyCallResultError,
    LogScanError,
    RpcError,
)
from ipor_fusion.redaction import redact_provider_urls
from ipor_fusion.types import Amount

T = TypeVar("T")

_logger = logging.getLogger(__name__)


# Failure modes of the event scans behind optional data (role holders, pending
# withdraw requests): a log scan the provider would not let complete
# (LogScanError), plus JSON-RPC and transport errors from the reads that follow.
# A node that rejects a read (RpcError) or does not answer it (requests').
_READ_ERRORS = (
    RpcError,
    requests.RequestException,
)
_ROLE_SCAN_ERRORS = (
    LogScanError,
    *_READ_ERRORS,
)


def _scan_or_none(func: Callable[[], T]) -> T | None:
    """An event scan behind optional data; None (never a partial result) when
    it cannot complete."""
    try:
        return func()
    except _ROLE_SCAN_ERRORS as exc:
        _logger.debug(
            "scan unavailable: %s: %s",
            type(exc).__name__,
            redact_provider_urls(str(exc)),
        )
        return None


def _safe_call(func: Callable[[], T]) -> T | None:
    """``None`` when the node rejects the read or does not answer it: the caller
    must report it (`_reported_call`), or a failed read passes for an absent
    value."""
    try:
        return func()
    except _READ_ERRORS as exc:
        _logger.debug(
            "_safe_call suppressed %s: %s",
            type(exc).__name__,
            redact_provider_urls(str(exc)),
        )
        return None


def _reported_call(func: Callable[[], T], name: str, failed: list[str]) -> T | None:
    """`_safe_call` for a value that is always there: a failure adds ``name``
    to ``failed``."""
    value = _safe_call(func)
    if value is None:
        failed.append(name)
    return value


def _unless_unimplemented(ctx: Web3Context, value: T | None, call: Call[T]) -> T | None:
    """An optional batch read, re-run when it failed: ``None`` only when the
    contract returned no data (it predates the getter); a revert or RPC error
    raises exactly what `Call.call(ctx)` would, so real failures stay loud."""
    if value is not None:
        return value
    try:
        return call.call(ctx)
    except EmptyCallResultError:
        return None


def _rewards_manager_address(
    current: ChecksumAddress | None, legacy: ChecksumAddress | None
) -> ChecksumAddress | None:
    """The rewards manager from the answers of both its getters: vaults before
    the RewardsClaimManager rename answer only the legacy one. None when neither
    answered, which leaves the manager, and so its balance, unknown."""
    return current if current is not None else legacy


def _add_rewards_manager_read(
    batch: Multicall3Batch, manager: ChecksumAddress | None
) -> BatchValue[Amount | None] | None:
    """Queue the read of the manager's balance; None when there is no manager to
    ask, because it is unknown or the zero address."""
    if manager is None or int(manager, 16) == 0:
        return None
    return batch.try_add(RewardsManager(manager).balance_of())


def _rewards_manager_balance(
    manager: ChecksumAddress | None, read: BatchValue[Amount | None] | None
) -> Amount | None:
    """The manager's balance; 0 for the zero address (no manager), None when
    the manager or its balance could not be read. ``read`` comes from
    `_add_rewards_manager_read`."""
    if read is not None:
        return read.value
    return None if manager is None else Amount(0)
