"""`validate_vault` uses no event log, so it sends no ``eth_getLogs``; a
snapshot read without the scans says "not read" (``None``), never "none".

The chain is the golden vault of ``test_vault_info_fetched_golden``, which has
a WithdrawManager, so that both scans are reachable.
"""

from __future__ import annotations

from _fake_rpc import FakeRpc
from test_vault_info_fetched_golden import (
    BLOCK,
    STORAGE,
    TIMESTAMP,
    VAULT,
    _handler,
)

from ipor_fusion import NullCache, Web3Context, fetch_vault_data, validate_vault
from ipor_fusion.types import ChainId


def _node() -> FakeRpc:
    return FakeRpc(
        chain_id=1,
        block=BLOCK,
        timestamp=TIMESTAMP,
        handler=_handler,
        storage=STORAGE,
    )


def _ctx(node: FakeRpc) -> Web3Context:
    return Web3Context(node, ChainId(1), cache=NullCache())


def test_validate_vault_sends_no_get_logs():
    node = _node()

    validate_vault(_ctx(node), VAULT, block=BLOCK, fuse_whitelist=False)

    assert "eth_call" in node.methods
    assert "eth_getLogs" not in node.methods


def test_snapshot_without_scans_is_unread_not_empty():
    scanned = fetch_vault_data(_ctx(_node()), VAULT, block=BLOCK)
    node = _node()

    skipped = fetch_vault_data(_ctx(node), VAULT, block=BLOCK, event_scans=False)

    assert "eth_getLogs" not in node.methods
    assert scanned.role_accounts == []
    assert skipped.role_accounts is None
    assert scanned.withdraw_manager_data is not None
    assert skipped.withdraw_manager_data is not None
    assert scanned.withdraw_manager_data.pending_requests == []
    assert skipped.withdraw_manager_data.pending_requests is None
    assert skipped.failed_reads == scanned.failed_reads
