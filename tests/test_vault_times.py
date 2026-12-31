"""Times a contract or a node can put past the year 9999: the documents keep the
raw integer and leave its ``*_utc`` twin null."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from _fake_rpc import FakeRpc
from _golden import mcp_tool_text
from click.testing import CliRunner
from eth_abi import encode
from eth_utils import keccak, to_checksum_address
from hypothesis import example, given, settings
from hypothesis import strategies as st
from test_hypercore_readers import _pending_state_raw
from test_vault_info_fetched_golden import (
    BLOCK,
    STORAGE,
    TIMESTAMP,
    VAULT,
    WITHDRAW_MANAGER,
    _fake_chain_config,
    _handler,
)

from ipor_fusion import (
    NullCache,
    Web3Context,
    build_vault_info_json,
    build_vault_validation_json,
    fetch_vault_data,
    validate_vault,
)
from ipor_fusion.cli.main import cli
from ipor_fusion.cli.vault_info_view import _print_hypercore_pending
from ipor_fusion.mcp.models import HyperCorePendingEntry, VaultInfoResponse
from ipor_fusion.readers.hypercore import HyperCorePendingReader
from ipor_fusion.timestamps import unix_to_iso
from ipor_fusion.types import MAX_UINT256, ChainId
from ipor_fusion.vault_info import _hypercore_pending_json

# 9999-12-31T23:59:59Z, the last second a datetime holds.
LAST_EPOCH = 253_402_300_799
# The first time `datetime.fromtimestamp` refuses with OSError instead of
# ValueError; from 2**63 on it raises OverflowError.
FIRST_OS_ERROR = 67_768_036_191_676_800
ACCOUNT = to_checksum_address("0x" + "ac" * 20)
TX = "0x" + "12" * 32

times = st.one_of(
    st.integers(1, 2**32 - 1),
    st.integers(TIMESTAMP + 1, MAX_UINT256),
    st.integers(FIRST_OS_ERROR, 2**63 - 1),
    st.sampled_from([LAST_EPOCH, LAST_EPOCH + 1, 2**63, 2**64, MAX_UINT256]),
)


def _selector(signature: str) -> bytes:
    return keccak(text=signature)[:4]


def _withdraw_log_filter(log_filter: object) -> bool:
    assert isinstance(log_filter, dict)
    return log_filter["address"] == [WITHDRAW_MANAGER]


class _Node(FakeRpc):
    """The fake chain of the fetched goldens with one pending request, whose
    times are the arguments."""

    def __init__(
        self, *, block_time: int, release: int, window_end: int, deployed: int
    ) -> None:
        def handler(to: str, data: bytes) -> bytes:
            if to_checksum_address(to) == WITHDRAW_MANAGER:
                if data[:4] == _selector("getLastReleaseFundsTimestamp()"):
                    return encode(["uint256"], [release])
                if data[:4] == _selector("requestInfo(address)"):
                    return encode(
                        ["uint256", "uint256", "bool", "uint256"],
                        [10**8, window_end, False, 86_400],
                    )
            return _handler(to, data)

        super().__init__(
            chain_id=1,
            block=BLOCK,
            timestamp=block_time,
            handler=handler,
            storage=STORAGE,
        )
        self._deployed = deployed

    def request(self, method: str, params: Sequence[object]) -> object:
        if method == "eth_getLogs" and _withdraw_log_filter(params[0]):
            data = encode(["address", "uint256", "uint32"], [ACCOUNT, 10**8, 2**32 - 1])
            return [
                {
                    "address": WITHDRAW_MANAGER,
                    "topics": [
                        "0x"
                        + keccak(
                            text="WithdrawRequestUpdated(address,uint256,uint32)"
                        ).hex()
                    ],
                    "data": "0x" + data.hex(),
                    "blockNumber": hex(BLOCK),
                    "transactionHash": TX,
                    "logIndex": "0x0",
                }
            ]
        if method == "eth_getCode" and params[1] == "0x0":
            return "0x"  # the vault appears in block 1
        if method == "eth_getTransactionByHash":
            return {
                "hash": TX,
                "from": ACCOUNT,
                "to": None,
                "input": "0x",
                "value": "0x0",
                "blockNumber": "0x1",
            }
        if method == "eth_getBlockByNumber" and params[0] == "0x1":
            return self._block_object() | {
                "number": "0x1",
                "timestamp": hex(self._deployed),
            }
        return super().request(method, params)


def _ctx(
    *,
    block_time: int = TIMESTAMP,
    release: int = TIMESTAMP,
    window_end: int = TIMESTAMP + 60,
    deployed: int = TIMESTAMP,
) -> Web3Context:
    node = _Node(
        block_time=block_time,
        release=release,
        window_end=window_end,
        deployed=deployed,
    )
    return Web3Context(node, ChainId(1), cache=NullCache())


def _expected(epoch: int) -> str | None:
    if epoch > LAST_EPOCH:
        return None
    return datetime.fromtimestamp(epoch, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@settings(derandomize=True, max_examples=40, deadline=None)
@given(release=times, window_end=times.filter(lambda t: t > TIMESTAMP))
@example(release=LAST_EPOCH + 1, window_end=TIMESTAMP + 60)
@example(release=TIMESTAMP, window_end=LAST_EPOCH + 1)
@example(release=MAX_UINT256, window_end=MAX_UINT256)
def test_withdraw_manager_times_keep_the_integer_and_drop_the_twin(
    release: int, window_end: int
) -> None:
    ctx = _ctx(release=release, window_end=window_end)

    document = build_vault_info_json(fetch_vault_data(ctx, VAULT, block=BLOCK))

    manager = document["withdraw_manager_details"]
    assert manager is not None and manager["pending_requests"] is not None
    (request,) = manager["pending_requests"]
    assert manager["last_release_funds_timestamp"] == release
    assert manager["last_release_funds_utc"] == _expected(release)
    assert request["end_withdraw_window_timestamp"] == window_end
    assert request["end_withdraw_window_utc"] == _expected(window_end)
    assert request["remaining_seconds"] == window_end - TIMESTAMP
    VaultInfoResponse.model_validate(document)


@settings(derandomize=True, max_examples=20, deadline=None)
@given(block_time=times)
@example(block_time=LAST_EPOCH + 1)
@example(block_time=MAX_UINT256)
def test_a_block_time_of_the_node_drops_the_twin(block_time: int) -> None:
    info = build_vault_info_json(
        fetch_vault_data(_ctx(block_time=block_time), VAULT, block=BLOCK)
    )
    validation = build_vault_validation_json(
        validate_vault(_ctx(block_time=block_time), VAULT, block=BLOCK), "ethereum"
    )

    for document in (info, validation):
        assert document["block_timestamp"] == block_time
        assert document["block_timestamp_utc"] == _expected(block_time)


@settings(derandomize=True, max_examples=500)
@given(epoch=st.one_of(times, st.integers(0, MAX_UINT256)))
@example(epoch=0)
@example(epoch=LAST_EPOCH)
@example(epoch=LAST_EPOCH + 1)
@example(epoch=FIRST_OS_ERROR - 1)
@example(epoch=FIRST_OS_ERROR)
@example(epoch=2**63 - 1)
@example(epoch=2**63)
def test_every_uint256_has_a_twin_or_none(epoch: int) -> None:
    assert unix_to_iso(epoch) == _expected(epoch)


ABSURD = {
    "block_time": MAX_UINT256,
    "release": 2**64,
    "window_end": MAX_UINT256,
    "deployed": LAST_EPOCH + 1,
}


@pytest.mark.parametrize(
    "absurd",
    [{name: value} for name, value in ABSURD.items()],
    ids=lambda case: next(iter(case)),
)
@pytest.mark.parametrize("command", ["info", "info --json", "validate", "mcp"])
def test_the_commands_and_the_mcp_tool_survive(
    absurd: dict[str, int], command: str, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_chain_config(tmp_path, monkeypatch)
    with (
        patch.object(Web3Context, "from_url", return_value=_ctx(**absurd)),
        patch("ipor_fusion.cli.vault_cmd._auto_save_vault", autospec=True),
        patch("ipor_fusion.vault_data.get_deployment_tx", return_value=(TX, None)),
    ):
        if command == "mcp":
            mcp_tool_text(
                "vault_info",
                {"vault_address": VAULT, "chain_id": 1, "block_number": BLOCK},
                VaultInfoResponse,
            )
            return
        name, *flags = command.split()
        result = CliRunner().invoke(
            cli,
            ["vault", name, VAULT, "--chain-id", "1", "--block-number", str(BLOCK)]
            + flags,
        )

    assert result.exception is None or isinstance(result.exception, SystemExit), (
        result.exception
    )
    # `validate` exits 1 on a critical verdict.
    assert result.exit_code in ((0, 1) if command == "validate" else (0,)), (
        result.output
    )
    (name,) = absurd
    if command == "info":
        assert "after year 9999" in result.output, result.output
    elif command == "info --json":
        document = json.loads(result.output)
        manager = document["withdraw_manager_details"]
        twin = {
            "block_time": lambda: document["block_timestamp_utc"],
            "release": lambda: manager["last_release_funds_utc"],
            "window_end": lambda: manager["pending_requests"][0][
                "end_withdraw_window_utc"
            ],
            "deployed": lambda: document["deployment"]["timestamp_utc"],
        }[name]
        assert twin() is None


@settings(derandomize=True, max_examples=30, deadline=None)
@given(until=st.integers(1, 2**64 - 1))
@example(until=LAST_EPOCH)
@example(until=LAST_EPOCH + 1)
@example(until=2**64 - 1)
def test_a_hypercore_pending_until_past_year_9999(until: int) -> None:
    state = (
        HyperCorePendingReader(VAULT, ACCOUNT)
        .pending_state()
        .decode(_pending_state_raw(pending=True, settled=False, pending_until=until))
    )

    document = _hypercore_pending_json(state)
    _print_hypercore_pending(state)

    assert document is not None
    assert document["pending_until"] == until
    assert document["pending_until_utc"] == _expected(until)
    HyperCorePendingEntry.model_validate(document)
