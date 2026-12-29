"""Chain reads recorded at one block, replayed offline.

A recording is a JSON file: ``block`` with its ``hash`` and ``timestamp``, ``calls`` (``"<to>:<calldata hex>"`` to
the return data hex, or ``null`` for a revert) and ``logs`` (each log's
address, topics, data and position). `replay(path)` gives a handler for
`_multicall.multicall_aware`, a `Web3Context.get_logs` and an
``eth.get_block`` stand-in that answer from it; a read the recording does not hold fails the test.

Record (or refresh) one with
``uv run python tests/_chain_recording.py <rpc url> <chain id> <block> <out.json> <vault>``;
it runs `read_morpho_vault` against the RPC at that block and keeps every
read it made.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from eth_utils import to_checksum_address
from hexbytes import HexBytes

from ipor_fusion.core.rpc_types import RpcLog
from ipor_fusion.errors import ContractRevertError


def _key(to: str, data: bytes) -> str:
    return f"{to_checksum_address(to)}:{bytes(data).hex()}"


def _log(raw: dict[str, Any]) -> RpcLog:
    return {
        "address": to_checksum_address(raw["address"]),
        "topics": [HexBytes(t) for t in raw["topics"]],
        "data": HexBytes(raw["data"]),
        "blockNumber": raw["blockNumber"],
        "logIndex": raw["logIndex"],
        "transactionHash": HexBytes(raw["transactionHash"]),
        "transactionIndex": raw.get("transactionIndex", 0),
        "blockHash": HexBytes(raw.get("blockHash", "0x" + "00" * 32)),
        "removed": False,
    }


class Replay:
    def __init__(self, path: Path) -> None:
        recording = json.loads(path.read_text("utf-8"))
        self.block: int = recording["block"]
        self.timestamp: int = recording["timestamp"]
        self.hash = HexBytes(recording["hash"])
        self._calls: dict[str, str | None] = recording["calls"]
        self._logs = [_log(raw) for raw in recording["logs"]]

    def get_block(self, *_: Any) -> dict[str, Any]:
        """The recorded block, whatever block is asked for."""
        return {"number": self.block, "hash": self.hash, "timestamp": self.timestamp}

    def has(self, to: str, data: bytes) -> bool:
        return _key(to, data) in self._calls

    def call(self, to: str, data: bytes) -> bytes:
        answer = self._calls[_key(to, data)]
        if answer is None:
            raise ContractRevertError("execution reverted (recorded)")
        return bytes.fromhex(answer)

    def get_logs(
        self, contract_address: str, topics: Sequence[str | Sequence[str]], **_: Any
    ) -> list[RpcLog]:
        first = topics[0]
        wanted = {HexBytes(t) for t in ([first] if isinstance(first, str) else first)}
        address = to_checksum_address(contract_address)
        return [
            log
            for log in self._logs
            if log["address"] == address and HexBytes(log["topics"][0]) in wanted
        ]


def _record(rpc: str, chain_id: int, block: int, out: Path, vault: str) -> None:
    from ipor_fusion.core.context import Web3Context
    from ipor_fusion.readers.morpho_vault import read_morpho_vault

    ctx = Web3Context.from_url(rpc).at_block(block)
    # Never the URL: it may carry an API key.
    assert ctx.chain_id == chain_id, f"expected chain {chain_id}, got {ctx.chain_id}"
    header = ctx.get_block()
    timestamp, block_hash = int(header["timestamp"]), header["hash"].to_0x_hex()
    calls: dict[str, str | None] = {}
    logs: list[dict[str, Any]] = []
    live_call: Callable[..., HexBytes] = ctx.call
    live_logs = ctx.get_logs

    def call(to: str, data: bytes, block_id: Any = None) -> HexBytes:
        try:
            answer = live_call(to, data, block_id)
        except ContractRevertError:
            calls[_key(to, data)] = None
            raise
        calls[_key(to, data)] = bytes(answer).hex()
        return answer

    def get_logs(*args: Any, **kwargs: Any) -> list[RpcLog]:
        found = live_logs(*args, **kwargs)
        logs.extend(
            {
                "address": log["address"],
                "topics": [HexBytes(t).to_0x_hex() for t in log["topics"]],
                "data": HexBytes(log["data"]).to_0x_hex(),
                "blockNumber": log["blockNumber"],
                "logIndex": log["logIndex"],
                "transactionHash": HexBytes(log["transactionHash"]).to_0x_hex(),
            }
            for log in found
        )
        return found

    # Every read one at a time, so each lands in the recording on its own key.
    from ipor_fusion.core import multicall

    setattr(multicall.Multicall3, "_fetch", lambda self, _calls: None)  # noqa: B010
    setattr(ctx, "call", call)  # noqa: B010
    setattr(ctx, "get_logs", get_logs)  # noqa: B010
    read_morpho_vault(ctx, to_checksum_address(vault))
    out.write_text(
        json.dumps(
            {
                "block": block,
                "hash": block_hash,
                "timestamp": timestamp,
                "calls": calls,
                "logs": logs,
            },
            indent=1,
        )
        + "\n",
        "utf-8",
    )


if __name__ == "__main__":
    url, chain, at, path, address = sys.argv[1:]
    _record(url, int(chain), int(at), Path(path), address)
