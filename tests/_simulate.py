"""Shared helpers for VaultSimulator-driven tests."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import count
from typing import Any
from unittest.mock import MagicMock

from _wire import URL

from ipor_fusion import SimulationResult, VaultSimulator
from ipor_fusion.core.rpc import RpcClient


class SimulateNode(RpcClient):
    """A node that knows blocks, all at ``timestamp``, and ``eth_simulateV1``.

    ``payloads`` keeps the parameters of every simulation. Each simulated call
    gets what `answer` returns, unless ``results`` is set: these are then the
    calls of the only block of the answer."""

    def __init__(self, timestamp: int = 1_790_000_000) -> None:
        super().__init__(URL)
        self.timestamp = timestamp
        self.payloads: list[Any] = []
        self.results: list[dict] | None = None

    def request(self, method: str, params: Sequence[object]) -> object:
        if method == "eth_getBlockByNumber":
            return {
                "number": "0x64",
                "hash": "0x" + "ab" * 32,
                "timestamp": hex(self.timestamp),
            }
        assert method == "eth_simulateV1", method
        self.payloads.append(params)
        if self.results is not None:
            return [{"calls": self.results}]
        index = count()
        return [
            {
                "calls": [
                    self.answer(next(index), block, call) for call in block["calls"]
                ]
            }
            for block in self.payloads[-1][0]["blockStateCalls"]
        ]

    def answer(self, _index: int, _block: dict, _call: dict) -> dict:
        """The result of call number ``_index`` of the run, made in ``_block``."""
        return ok_result()


def ok_result(value: int | None = None, logs: Sequence[dict] = ()) -> dict:
    """A successful call that returned ``value`` as one word, or nothing."""
    data = "" if value is None else value.to_bytes(32, "big").hex()
    return {
        "status": "0x1",
        "returnData": "0x" + data,
        "gasUsed": "0x0",
        "logs": list(logs),
    }


def run_with_response(sim: VaultSimulator, result: object) -> SimulationResult:
    """Run ``sim`` (built over a ``MagicMock`` rpc) against ``result`` as the
    node's ``eth_simulateV1`` answer."""
    rpc = sim._rpc
    assert isinstance(rpc, MagicMock)
    rpc.get_block.return_value = {"timestamp": 1_790_000_000}
    rpc.request.return_value = result
    return sim.run()


def assert_all_success(result: SimulationResult) -> None:
    """Fail with a readable summary of the first revert if any call failed."""
    if result.all_success:
        return
    failed = [(c.label, c.error) for c in result.failed_calls]
    raise AssertionError(f"calls failed: {failed} (reason={result.revert_reason})")


def simulate_response(**call_result: object) -> list[dict]:
    """One `eth_simulateV1` block wrapping a single call result.

    Just the envelope `VaultSimulator.run` expects as `result`; the caller
    supplies whatever call fields its scenario needs (`status`, `returnData`,
    `gasUsed`, `logs`, `error`)."""
    return [{"calls": [call_result]}]


def address_substrate(addr: str) -> bytes:
    """Pad an EVM address into a 32-byte substrate value (left-zero-padded)."""
    return bytes.fromhex(addr.removeprefix("0x").lower().rjust(64, "0"))
