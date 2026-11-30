"""Provider availability is separate from HyperCore SDK correctness."""

from collections.abc import Sequence
from inspect import unwrap
from unittest.mock import patch

import _live
import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from test_hypercore_live import ctx
from web3.providers import BaseProvider
from web3.types import RPCEndpoint, RPCResponse

SOURCE = "HYPEREVM_PROVIDER_URL"
BLOCK = 12345


class _Node(BaseProvider):
    def __init__(self, response: RPCResponse | Exception) -> None:
        super().__init__()
        self.response = response
        self.probes: list[Sequence[object]] = []

    def make_request(
        self, method: RPCEndpoint, params: Sequence[object]
    ) -> RPCResponse:
        if method == "eth_chainId":
            return {"jsonrpc": "2.0", "id": 1, "result": "0x3e7"}
        if method == "eth_blockNumber":
            return {"jsonrpc": "2.0", "id": 1, "result": hex(BLOCK)}
        assert method == "eth_call"
        self.probes.append(params)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


@pytest.fixture(autouse=True)
def source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SOURCE, "https://rpc.example")
    monkeypatch.delenv("IPOR_FUSION_REQUIRE_LIVE", raising=False)


def test_missing_required_provider_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SOURCE)
    monkeypatch.setenv("IPOR_FUSION_REQUIRE_LIVE", SOURCE)
    try:
        with pytest.raises(pytest.fail.Exception, match="required in this run"):
            unwrap(ctx)()
    except pytest.skip.Exception:
        pytest.fail("required provider was incorrectly skipped")


@given(st.one_of(st.integers(0, 2**64 - 1), st.integers(0, 2**256 - 1)))
@example(0)
@example(1)
@example(2**64 - 1)
@example(2**64)
@example(2**256 - 1)
def test_only_a_positive_abi_uint64_is_available(value: int) -> None:
    node = _Node(
        {"jsonrpc": "2.0", "id": 1, "result": "0x" + value.to_bytes(32, "big").hex()}
    )
    with patch.object(_live.Web3, "HTTPProvider", autospec=True, return_value=node):
        if 0 < value < 2**64:
            context = _live.hypercore_context(SOURCE)
            assert context.default_block == BLOCK
            assert context.chain_id == 999
            assert context.web3.provider is node
        else:
            with pytest.raises(pytest.skip.Exception, match="L1 block precompile"):
                _live.hypercore_context(SOURCE)
    assert node.probes == [
        [
            {
                "to": "0x0000000000000000000000000000000000000809",
                "data": "0x",
                "gas": hex(121_000),
            },
            hex(BLOCK),
        ]
    ]


@pytest.mark.parametrize(
    "result", [None, "0x", "0x01", "0x" + "gg" * 32, "ff" * 33, 1, []]
)
def test_malformed_probe_skips(result: object) -> None:
    node = _Node({"jsonrpc": "2.0", "id": 1, "result": result})
    with (
        patch.object(_live.Web3, "HTTPProvider", autospec=True, return_value=node),
        pytest.raises(pytest.skip.Exception, match="L1 block precompile"),
    ):
        _live.hypercore_context(SOURCE)


@pytest.mark.parametrize("required", [False, True])
def test_unavailable_probe_obeys_required_source(
    monkeypatch: pytest.MonkeyPatch, required: bool
) -> None:
    if required:
        monkeypatch.setenv("IPOR_FUSION_REQUIRE_LIVE", SOURCE)
    node = _Node(OSError("https://rpc.example/private-key"))
    with (
        patch.object(_live.Web3, "HTTPProvider", autospec=True, return_value=node),
        pytest.raises(
            pytest.fail.Exception if required else pytest.skip.Exception
        ) as exc,
    ):
        _live.hypercore_context(SOURCE)
    assert "OSError" in str(exc.value)
    assert "private-key" not in str(exc.value)
    assert exc.value.__context__ is None


def test_programming_errors_are_not_skipped() -> None:
    node = _Node(RuntimeError("broken probe"))
    with (
        patch.object(_live.Web3, "HTTPProvider", autospec=True, return_value=node),
        pytest.raises(RuntimeError, match="broken probe"),
    ):
        _live.hypercore_context(SOURCE)


def test_rpc_error_is_unavailable_even_with_a_valid_result() -> None:
    node = _Node(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {"code": -32000, "message": "private provider detail"},
            "result": "0x" + (1).to_bytes(32, "big").hex(),
        }
    )
    with (
        patch.object(_live.Web3, "HTTPProvider", autospec=True, return_value=node),
        pytest.raises(pytest.skip.Exception, match="L1 block precompile") as exc,
    ):
        _live.hypercore_context(SOURCE)
    assert "private provider detail" not in str(exc.value)
