"""`RpcClient` on its own: what it does with an answer no node should send, and
with a connection that fails. The transport tests talk to a real local server."""

from __future__ import annotations

import json
import pickle
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
import requests
from _wire import URL, answering, error, result
from eth_utils import to_checksum_address
from hypothesis import example, given, settings
from hypothesis import strategies as st

from ipor_fusion import (
    ContractRevertError,
    MalformedRpcResponseError,
    PanicRevertError,
    RpcError,
    RpcResponseError,
    parse_tx_hash,
)
from ipor_fusion.core import rpc
from ipor_fusion.core.rpc import RpcClient
from ipor_fusion.core.rpc_codec import encode_block

ADDRESS = to_checksum_address("0x" + "c1" * 20)
HASH = parse_tx_hash("0x" + "ab" * 32)
CALL: dict[str, Any] = {"to": ADDRESS, "data": b"\x01\x02\x03\x04"}

READS: dict[str, Callable[[RpcClient], object]] = {
    "eth_chainId": lambda c: c.chain_id(),
    "eth_blockNumber": lambda c: c.block_number(),
    "eth_gasPrice": lambda c: c.gas_price(),
    "eth_getBlockByNumber": lambda c: c.get_block("latest"),
    "eth_getLogs": lambda c: c.get_logs({"address": [ADDRESS]}),
    "eth_call": lambda c: c.call(CALL, "latest"),
    "eth_estimateGas": lambda c: c.estimate_gas(CALL, "latest"),
    "eth_getCode": lambda c: c.get_code(ADDRESS, "latest"),
    "eth_getStorageAt": lambda c: c.get_storage_at(ADDRESS, 0, "latest"),
    "eth_getTransactionCount": lambda c: c.get_transaction_count(ADDRESS, "latest"),
    "eth_getTransactionByHash": lambda c: c.get_transaction(HASH),
    "eth_getTransactionReceipt": lambda c: c.get_transaction_receipt(HASH),
    "eth_sendRawTransaction": lambda c: c.send_raw_transaction(b"\x01"),
}

# ── Answers no node should send ─────────────────────────────────────────

scalars = (
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False)
    | st.text(max_size=12)
    | st.sampled_from(["0x", "0x0", "0xzz", "0x" + "1" * 40, "0x" + "2" * 64])
)
FIELDS = ["address", "topics", "data", "number", "hash", "timestamp", "logs", "status"]
FIELDS += ["transactionHash", "blockNumber", "from", "to", "input", "value", "code"]
FIELDS += ["message", "withdrawals", "transactions"]
json_values = st.recursive(
    scalars,
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(st.sampled_from(FIELDS), inner, max_size=16)
    ),
    max_leaves=20,
)


CLIENT = RpcClient(URL)


@given(value=json_values)
@example(value=[{"address": "0x", "topics": 1, "data": None}])
@settings(max_examples=300, deadline=None)
def test_any_result_decodes_or_raises_an_rpc_error(value: object):
    with answering(result(value)):
        for read in READS.values():
            try:
                read(CLIENT)
            except RpcError as exc:
                str(exc)


@given(value=json_values | st.fixed_dictionaries({}, optional={"code": scalars}))
@settings(max_examples=300, deadline=None)
def test_any_error_raises_an_rpc_error(value: object):
    with answering(error(value)):
        for method, read in READS.items():
            if method == "eth_getTransactionReceipt":
                continue  # an unknown transaction has no receipt, not an error
            with pytest.raises(RpcError):
                read(CLIENT)


@given(body=st.binary(max_size=60) | json_values.map(lambda v: json.dumps(v).encode()))
@example(body=b"[" * 200_000)
@example(body=b'{"jsonrpc":"2.0","id":1,"result":' + b"9" * 5000 + b"}")
@example(body=b"")
@settings(max_examples=300, deadline=None)
def test_any_body_raises_an_rpc_error(body: bytes):
    with answering(lambda _: body), pytest.raises(MalformedRpcResponseError):
        RpcClient(URL).chain_id()


@pytest.mark.parametrize(
    "response",
    [
        {"id": 1, "result": "0x1"},
        {"jsonrpc": "1.0", "id": 1, "result": "0x1"},
        {"jsonrpc": "2.0", "id": 1},
        {"jsonrpc": "2.0", "id": 1, "result": "0x1", "error": {}},
        {"jsonrpc": "2.0", "result": "0x1"},
        {"jsonrpc": "2.0", "id": None, "result": "0x1"},
        # Another request's answer, which rpc would take for this one's.
        {"jsonrpc": "2.0", "id": 2, "result": "0x1"},
        {"jsonrpc": "2.0", "id": "2", "result": "0x1"},
    ],
)
def test_an_envelope_that_is_not_this_requests_answer(response: object):
    with answering(lambda _: response), pytest.raises(MalformedRpcResponseError):
        RpcClient(URL).chain_id()


@pytest.mark.parametrize("size", [0, 31, 33])
def test_a_hash_has_32_bytes(size: int):
    log = {"address": ADDRESS, "topics": ["0x" + "ab" * size], "data": "0x"}
    with answering(result([log])), pytest.raises(MalformedRpcResponseError):
        RpcClient(URL).get_logs({"address": [ADDRESS]})


def test_an_id_may_come_back_as_text_or_null_with_an_error():
    with answering(lambda _: {"jsonrpc": "2.0", "id": "1", "result": "0x1"}):
        assert RpcClient(URL).chain_id() == 1
    unread = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "?"}}
    with answering(lambda _: unread), pytest.raises(RpcResponseError) as caught:
        RpcClient(URL).chain_id()
    assert (caught.value.code, str(caught.value)) == (-32700, "? (code -32700)")


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ("Reverted 0x08c379a0", "0x08c379a0"),
        ("Reverted 0x", "0x"),
        ({"message": "boom", "data": "0x01020304"}, "0x01020304"),
    ],
)
def test_revert_data_is_found_where_a_node_puts_it(data: object, expected: str):
    node_error = {"code": -32015, "message": "VM execution error.", "data": data}
    with answering(error(node_error)), pytest.raises(ContractRevertError) as caught:
        RpcClient(URL).call(CALL, "latest")
    assert caught.value.data == expected


def test_a_revert_without_a_message_still_says_so():
    node_error = {"code": 3, "message": "", "data": "0x"}
    with answering(error(node_error)), pytest.raises(ContractRevertError) as caught:
        RpcClient(URL).call(CALL, "latest")
    assert str(caught.value) == "execution reverted"


@pytest.mark.parametrize(
    "exc",
    [
        RpcResponseError("rate limited", -32005, {"rps": 1}),
        ContractRevertError("execution reverted", "0x01020304"),
        PanicRevertError("execution reverted", None),
    ],
)
def test_errors_survive_pickling(exc: RpcError):
    restored = pickle.loads(pickle.dumps(exc))  # noqa: S301 -- our own bytes
    assert type(restored) is type(exc)
    assert vars(restored) == vars(exc)
    assert str(restored) == str(exc)


# ── Parameters ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("block", [-1, "newest", "", "0x", "12", b"\x01", "0xzz"])
def test_a_block_that_names_nothing_is_refused_before_sending(block: Any):
    with answering(result("0x")) as seen, pytest.raises(ValueError, match="block|neg"):
        RpcClient(URL).get_code(ADDRESS, block)
    assert seen == []


def test_block_parameters():
    assert encode_block(0) == "0x0"
    assert encode_block("safe") == "safe"
    assert encode_block(bytes.fromhex("ab" * 32)) == HASH


def test_absent_call_fields_are_left_out():
    with answering(result("0x")) as seen:
        RpcClient(URL).call({"to": None, "data": b"\x01", "value": 5}, 1)
    assert seen[0]["params"] == [{"data": "0x01", "value": "0x5"}, "0x1"]


# ── Receipts ────────────────────────────────────────────────────────────

RECEIPT = {"transactionHash": HASH, "blockNumber": "0x1", "status": "0x1", "logs": []}


def test_the_wait_goes_on_while_there_is_no_receipt():
    answers: list[dict[str, object]] = [
        {"result": None},
        {"error": {"code": -32000, "message": "transaction not found"}},
        {
            "error": {
                "code": -32000,
                "message": "transaction indexing is in progress",
            }
        },
        {"result": RECEIPT},
    ]
    with answering(lambda r: {"jsonrpc": "2.0", "id": r["id"], **answers.pop(0)}):
        receipt = RpcClient(URL).wait_for_receipt(HASH, poll_s=0)
    assert receipt is not None
    assert receipt["status"] == 1
    assert answers == []


def test_the_wait_ends_without_a_receipt():
    with answering(result(None)) as seen:
        waited = RpcClient(URL).wait_for_receipt(HASH, timeout_s=0.05, poll_s=0.01)
    assert waited is None
    assert len(seen) > 1


def test_the_wait_raises_what_is_not_a_missing_receipt():
    refusal = error({"code": -32005, "message": "rate limited"})
    with answering(refusal), pytest.raises(RpcResponseError):
        RpcClient(URL).wait_for_receipt(HASH)


# ── Transport ───────────────────────────────────────────────────────────


class _Node:
    """A local HTTP server. ``script`` holds one step per request: a status, or
    ``"cut"`` (part of the body, then a closed connection), ``"drop"`` (closed
    without an answer) or ``"stall"``. Past its end every answer is 200.
    ``retry_after`` is sent with every answer that is not a 200."""

    def __init__(
        self,
        script: list[int | str],
        delay_s: float = 0.0,
        retry_after: str | None = None,
    ):
        self.script = script
        self.retry_after = retry_after
        self.requests: list[str] = []
        self.agents: set[str] = set()
        self.connections: set[object] = set()
        self.in_flight = 0
        self.peak = 0
        self.lock = threading.Lock()
        self.delay_s = delay_s
        self.url = ""


def _handler(node: _Node) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self) -> None:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with node.lock:
                node.requests.append(request["method"])
                node.agents.add(self.headers["User-Agent"])
                node.connections.add(self.client_address)
                node.in_flight += 1
                node.peak = max(node.peak, node.in_flight)
                step = node.script.pop(0) if node.script else 200
            time.sleep(node.delay_s)
            with node.lock:
                node.in_flight -= 1
            self._answer(step, request["id"])

        def _answer(self, step: int | str, request_id: int) -> None:
            body = json.dumps(
                {"jsonrpc": "2.0", "id": request_id, "result": "0x" + "ab" * 32}
            ).encode()
            if step in {"drop", "stall"}:
                time.sleep(0.4 if step == "stall" else 0)
                self.close_connection = True
                return
            self.send_response(step if isinstance(step, int) else 200)
            if node.retry_after is not None and step != 200:
                self.send_header("Retry-After", node.retry_after)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[:10] if step == "cut" else body)
            self.close_connection = step == "cut"

        def log_message(self, format: str, *args: object) -> None:
            pass

    return Handler


@contextmanager
def _serving(node: _Node) -> Iterator[_Node]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(node))
    node.url = f"http://127.0.0.1:{server.server_port}/v2/secret-key"
    thread = threading.Thread(target=server.serve_forever, args=(0.01,))
    thread.start()
    try:
        yield node
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.fixture(autouse=True)
def _short_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rpc, "_BACKOFF_S", 0.001)


@pytest.mark.parametrize("step", [408, 429, 500, 502, 503, "cut", "drop", "stall"])
def test_a_read_is_repeated_after_a_failure_that_may_pass(step: int | str):
    with _serving(_Node([step] * 4)) as node:
        assert RpcClient(node.url, timeout_s=0.2).block_number() > 0
    assert len(node.requests) == 5


@pytest.mark.parametrize("step", [503, "drop"])
def test_a_read_gives_up_after_five_attempts(step: int | str):
    with (
        _serving(_Node([step] * 9)) as node,
        pytest.raises(requests.RequestException),
    ):
        RpcClient(node.url).block_number()
    assert len(node.requests) == 5


@pytest.mark.parametrize("status", [400, 401, 403, 404, 413])
def test_a_rejected_request_is_not_repeated(status: int):
    with (
        _serving(_Node([status] * 9)) as node,
        pytest.raises(requests.HTTPError) as caught,
    ):
        RpcClient(node.url).block_number()
    assert caught.value.response.status_code == status
    assert len(node.requests) == 1


@pytest.mark.parametrize("step", [503, "cut", "drop", "stall"])
@pytest.mark.parametrize(
    "read",
    [
        READS["eth_sendRawTransaction"],
        READS["eth_getLogs"],
        lambda c: c.request("eth_simulateV1", []),
    ],
    ids=["eth_sendRawTransaction", "eth_getLogs", "eth_simulateV1"],
)
def test_a_post_a_log_query_and_a_simulation_go_out_once(
    read: Callable[[RpcClient], object], step: int | str
):
    with (
        _serving(_Node([step] * 9)) as node,
        pytest.raises(requests.RequestException),
    ):
        read(RpcClient(node.url, timeout_s=0.2))
    assert len(node.requests) == 1


def test_threads_share_connections_and_the_limit_holds():
    limit = threading.BoundedSemaphore(3)
    with _serving(_Node([], delay_s=0.01)) as node:
        client = RpcClient(node.url, slots=limit)
        for _ in range(3):  # short-lived pools, as the vault reads use
            with ThreadPoolExecutor(10) as pool:
                numbers = list(pool.map(lambda _: client.block_number(), range(20)))
            assert len(numbers) == 20
    assert node.peak == 3
    assert len(node.connections) == 3
    assert len(node.requests) == 60


def test_a_failed_request_gives_its_slot_back():
    limit = threading.BoundedSemaphore(1)
    with _serving(_Node([400])) as node:
        client = RpcClient(node.url, slots=limit)
        with pytest.raises(requests.HTTPError):
            client.block_number()
        assert client.block_number() > 0


def test_the_client_names_itself():
    with _serving(_Node([])) as node:
        RpcClient(node.url).block_number()
    (agent,) = node.agents
    assert agent.startswith("ipor-fusion.py/")
