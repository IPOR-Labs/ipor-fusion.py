"""An `RpcClient` over a fixed chain: what it answers goes through the client's
own decoding, so the SDK code above it runs unpatched.

`FakeRpc(chain_id, block, timestamp, handler, storage)` answers ``eth_call``
with ``handler(to, calldata)`` (Multicall3 ``aggregate3`` batches are unpacked
by `_multicall.multicall_aware`; a handler raising `ContractRevertError` is a
revert), ``eth_getStorageAt`` from ``storage`` (zero elsewhere),
``eth_getCode`` with code everywhere, ``eth_getLogs`` with no logs, and the
block queries with one fixed block. Any other method fails the test.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from _multicall import multicall_aware
from _wire import URL
from eth_utils import to_checksum_address

from ipor_fusion.core import rpc_codec
from ipor_fusion.core.rpc import RpcClient
from ipor_fusion.errors import ContractRevertError

Handler = Callable[[str, bytes], bytes]

BLOCK_HASH = "0x" + "ab" * 32


class FakeRpc(RpcClient):
    def __init__(
        self,
        *,
        chain_id: int,
        block: int,
        timestamp: int,
        handler: Handler,
        storage: Mapping[tuple[str, int], bytes] | None = None,
    ) -> None:
        super().__init__(URL)
        self._chain_id = chain_id
        self._block = block
        self._timestamp = timestamp
        self._call = multicall_aware(handler)
        self._storage = {
            (to_checksum_address(address), slot): value
            for (address, slot), value in (storage or {}).items()
        }
        self.methods: list[str] = []

    def request(self, method: str, params: Sequence[object]) -> object:
        self.methods.append(method)
        response: dict[str, object] = {"jsonrpc": "2.0", "id": 1}
        try:
            response["result"] = self._answer(method, params)
        except ContractRevertError as exc:
            response["error"] = {"code": 3, "message": f"execution reverted: {exc}"}
        return rpc_codec.unwrap(response, 1, executes=method == "eth_call")

    def _answer(self, method: str, params: Sequence[object]) -> object:
        if method == "eth_chainId":
            return hex(self._chain_id)
        if method == "eth_blockNumber":
            return hex(self._block)
        if method in ("eth_getBlockByNumber", "eth_getBlockByHash"):
            return self._block_object()
        if method == "eth_call":
            (tx, _block, *_) = params
            assert isinstance(tx, dict)
            data = bytes.fromhex(str(tx.get("data") or tx.get("input"))[2:])
            return "0x" + bytes(self._call(str(tx["to"]), data)).hex()
        if method == "eth_getStorageAt":
            address, slot, _block = params
            key = (to_checksum_address(str(address)), int(str(slot), 16))
            return "0x" + self._storage.get(key, bytes(32)).rjust(32, b"\0").hex()
        if method == "eth_getCode":
            return "0x6080"
        if method == "eth_getLogs":
            return []
        raise AssertionError(f"unexpected RPC method {method} {params}")

    def _block_object(self) -> dict[str, object]:
        return {
            "number": hex(self._block),
            "hash": BLOCK_HASH,
            "parentHash": "0x" + "aa" * 32,
            "timestamp": hex(self._timestamp),
            "transactions": [],
            "gasLimit": hex(30_000_000),
            "gasUsed": "0x0",
            "baseFeePerGas": "0x1",
            "miner": "0x" + "00" * 20,
            "difficulty": "0x0",
            "extraData": "0x",
            "logsBloom": "0x" + "00" * 256,
            "nonce": "0x" + "00" * 8,
            "receiptsRoot": "0x" + "00" * 32,
            "sha3Uncles": "0x" + "00" * 32,
            "size": "0x0",
            "stateRoot": "0x" + "00" * 32,
            "transactionsRoot": "0x" + "00" * 32,
            "uncles": [],
        }
