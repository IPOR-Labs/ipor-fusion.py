"""What goes over the JSON-RPC wire: request parameters in, answers out.

An answer is untrusted input. Decoding either returns the documented Python
types or raises an `RpcError`; no other exception escapes for any JSON value.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import TypeAlias

from eth_typing import ChecksumAddress
from eth_utils import encode_hex, to_checksum_address
from hexbytes import HexBytes

from ipor_fusion.core.rpc_types import BlockId
from ipor_fusion.errors import (
    PANIC_SELECTOR,
    BlockNotFoundError,
    ContractRevertError,
    MalformedRpcResponseError,
    PanicRevertError,
    RpcMethodUnavailableError,
    RpcResponseError,
    RpcTimeoutError,
    TransactionNotFoundError,
)

Decoder: TypeAlias = Callable[[object], object]

_BLOCK_TAGS = frozenset({"latest", "earliest", "pending", "safe", "finalized"})
_HEX = re.compile(r"0x[0-9a-fA-F]*")
_HEX_NUMBER = re.compile(r"0x[0-9a-fA-F]+")
_HASH_BYTES = 32
_ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")

_METHOD_NOT_FOUND = -32601
_REVERT_CODE = 3
_SELECTOR_BYTES = 4
# Nodes word a revert differently: "execution reverted" (capitalized by Besu),
# "VM Exception while processing transaction: revert" (Hardhat, Ganache), "Failed
# to call: InvalidTransaction(Revert(RevertError { output: None }))" (some
# revm/reth-based nodes).
_REVERT_WORD = "revert"
# OpenEthereum and Nethermind put the revert data behind this word.
_REVERTED_PREFIX = "Reverted "


# ── Requests ────────────────────────────────────────────────────────────


def encode_quantity(value: int) -> str:
    if value < 0:
        raise ValueError(f"a JSON-RPC quantity must be non-negative, got {value}")
    return hex(value)


def encode_block(block: BlockId) -> str:
    """The block parameter; raises ``ValueError`` on text that names no block."""
    if isinstance(block, int):
        return encode_quantity(block)
    if isinstance(block, bytes):
        if len(block) != _HASH_BYTES:
            raise ValueError(f"a block hash has 32 bytes, got {len(block)}")
        return encode_hex(block)
    if block in _BLOCK_TAGS or _HEX_NUMBER.fullmatch(block):
        return block
    raise ValueError(f"not a block number, tag or hash: {block!r}")


def is_block_hash(encoded_block: str) -> bool:
    return len(encoded_block) == 2 + 2 * _HASH_BYTES


def encode_fields(fields: Mapping[str, object]) -> dict[str, object]:
    """A call or filter object: numbers and bytes as hex, absent fields left out."""
    return {key: _encode(value) for key, value in fields.items() if value is not None}


def _encode(value: object) -> object:
    if isinstance(value, int) and not isinstance(value, bool):
        return encode_quantity(value)
    if isinstance(value, bytes):
        return encode_hex(value)
    return value


# ── The response envelope ───────────────────────────────────────────────


def unwrap(response: object, request_id: int, *, executes: bool) -> object:
    """The ``result`` of a JSON-RPC response, or the `RpcError` its error stands
    for. ``executes`` marks a method that runs contract code (``eth_call``,
    ``eth_estimateGas``), the only ones whose error can be a revert."""
    if not isinstance(response, dict) or response.get("jsonrpc") != "2.0":
        raise _malformed("not a JSON-RPC 2.0 response", response)
    if ("error" in response) == ("result" in response):
        raise _malformed("needs either a result or an error", response)
    answered = response.get("id")
    # A node that could not read the request answers with a null id.
    unread = answered is None and "error" in response
    if not unread and answered not in (request_id, str(request_id)):
        raise _malformed(f"answers another request than {request_id}", response)
    if "result" in response:
        return response["result"]
    raise _node_error(response["error"], executes=executes)


def _node_error(error: object, *, executes: bool) -> Exception:
    if not isinstance(error, dict):
        return _malformed("error is not an object", error)
    message, code = error.get("message"), error.get("code")
    if not isinstance(message, str):
        return _malformed("error has no message", error)
    if not isinstance(code, int) or isinstance(code, bool):
        return _malformed("error has no integer code", error)
    data = error.get("data")
    if executes:
        revert = _revert(message, code, data)
        if revert is not None:
            return revert
    if message == "transaction not found":
        return TransactionNotFoundError(message)
    if code == _METHOD_NOT_FOUND:
        return RpcMethodUnavailableError(message, code, data)
    if "request timed out" in message.lower():
        return RpcTimeoutError(message, code, data)
    return RpcResponseError(message, code, data)


def _revert(message: str, code: int, data: object) -> ContractRevertError | None:
    """The revert an error reports, if it proves one: revert data, the code
    kept for reverts, or a text that says so. Anything else (a
    rate limit, an upstream outage) says nothing about the contract, whatever
    its ``data`` holds."""
    if isinstance(data, dict):  # Hardhat nests the revert data
        data = data.get("data")
    returned = _revert_data(data)
    proven = (
        (returned is not None and len(HexBytes(returned)) >= _SELECTOR_BYTES)
        or code == _REVERT_CODE
        or _REVERT_WORD in message.lower()
        or (isinstance(data, str) and _REVERT_WORD in data.lower())
    )
    if not proven:
        return None
    text = message or "execution reverted"
    if returned is not None and HexBytes(returned).startswith(PANIC_SELECTOR):
        return PanicRevertError(text, returned)
    return ContractRevertError(text, returned)


def _revert_data(data: object) -> str | None:
    """The 0x hex a contract reverted with."""
    if not isinstance(data, str):
        return None
    data = data.removeprefix(_REVERTED_PREFIX)
    return data if _HEX.fullmatch(data) else None


def _malformed(reason: str, value: object) -> MalformedRpcResponseError:
    return MalformedRpcResponseError(f"{reason}: {_excerpt(value)}")


def _excerpt(value: object) -> str:
    try:
        return repr(value)[:200]
    except (RecursionError, ValueError):  # nested too deep, or a too long integer
        return f"<{type(value).__name__}>"


# ── Results ─────────────────────────────────────────────────────────────


def decode_quantity(value: object) -> int:
    if isinstance(value, str) and _HEX_NUMBER.fullmatch(value):
        return int(value, 16)
    # Some nodes send plain JSON numbers.
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    raise _malformed("not a quantity", value)


def decode_bytes(value: object) -> HexBytes:
    if isinstance(value, str) and _HEX.fullmatch(value):
        return HexBytes(value)
    raise _malformed("not hex data", value)


def decode_hash(value: object) -> HexBytes:
    decoded = decode_bytes(value)
    if len(decoded) != _HASH_BYTES:
        raise _malformed("not a 32-byte hash", value)
    return decoded


def decode_address(value: object) -> ChecksumAddress:
    if isinstance(value, str) and _ADDRESS.fullmatch(value):
        return to_checksum_address(value)
    raise _malformed("not an address", value)


def _list_of(decode: Decoder) -> Decoder:
    def decode_list(value: object) -> list[object]:
        if not isinstance(value, list):
            raise _malformed("not a list", value)
        return [decode(item) for item in value]

    return decode_list


def _object(required: tuple[str, ...], fields: Mapping[str, Decoder]) -> Decoder:
    """Decodes an object field by field. A null stays ``None`` (a pending block
    has no number) and a field not listed is passed on as the node sent it, so
    a chain's extra fields never fail a read."""

    def decode_object(value: object) -> dict[str, object]:
        if not isinstance(value, dict):
            raise _malformed("not an object", value)
        missing = [key for key in required if key not in value]
        if missing:
            raise _malformed(f"lacks {', '.join(missing)}", value)
        return {
            key: item if item is None or key not in fields else fields[key](item)
            for key, item in value.items()
        }

    return decode_object


_decode_log = _object(
    ("address", "topics", "data"),
    {
        "address": decode_address,
        "topics": _list_of(decode_hash),
        "data": decode_bytes,
        "blockHash": decode_hash,
        "blockNumber": decode_quantity,
        "transactionHash": decode_hash,
        "transactionIndex": decode_quantity,
        "logIndex": decode_quantity,
    },
)
decode_logs = _list_of(_decode_log)

decode_receipt = _object(
    ("transactionHash", "blockNumber", "status", "logs"),
    {
        "transactionHash": decode_hash,
        "transactionIndex": decode_quantity,
        "blockHash": decode_hash,
        "blockNumber": decode_quantity,
        "from": decode_address,
        "to": decode_address,
        "contractAddress": decode_address,
        "cumulativeGasUsed": decode_quantity,
        "gasUsed": decode_quantity,
        "effectiveGasPrice": decode_quantity,
        "blobGasUsed": decode_quantity,
        "blobGasPrice": decode_quantity,
        "logs": decode_logs,
        "logsBloom": decode_bytes,
        "status": decode_quantity,
        "type": decode_quantity,
    },
)

decode_transaction = _object(
    ("hash", "from", "to", "input", "value", "blockNumber"),
    {
        "hash": decode_hash,
        "blockHash": decode_hash,
        "blockNumber": decode_quantity,
        "transactionIndex": decode_quantity,
        "from": decode_address,
        "to": decode_address,
        "input": decode_bytes,
        # Some clients send these beside the standard fields.
        "data": decode_bytes,
        "raw": decode_bytes,
        "publicKey": decode_bytes,
        "standardV": decode_quantity,
        "value": decode_quantity,
        "nonce": decode_quantity,
        "gas": decode_quantity,
        "gasPrice": decode_quantity,
        "maxFeePerGas": decode_quantity,
        "maxPriorityFeePerGas": decode_quantity,
        "maxFeePerBlobGas": decode_quantity,
        "chainId": decode_quantity,
        "type": decode_quantity,
        "v": decode_quantity,
        "yParity": decode_quantity,
        "r": decode_bytes,
        "s": decode_bytes,
    },
)

decode_block = _object(
    ("number", "hash", "timestamp"),
    {
        "number": decode_quantity,
        "hash": decode_hash,
        "parentHash": decode_hash,
        "timestamp": decode_quantity,
        "baseFeePerGas": decode_quantity,
        "gasLimit": decode_quantity,
        "gasUsed": decode_quantity,
        "size": decode_quantity,
        "difficulty": decode_quantity,
        "totalDifficulty": decode_quantity,
        "blobGasUsed": decode_quantity,
        "excessBlobGas": decode_quantity,
        "miner": decode_address,
        # Any length: Avalanche puts 66 bytes in extraData, not 32.
        "extraData": decode_bytes,
        "logsBloom": decode_bytes,
        "mixHash": decode_bytes,
        "nonce": decode_bytes,
        "sha3Uncles": decode_bytes,
        "receiptsRoot": decode_bytes,
        "stateRoot": decode_bytes,
        "transactionsRoot": decode_bytes,
        "withdrawalsRoot": decode_bytes,
        "parentBeaconBlockRoot": decode_bytes,
        "requestsHash": decode_bytes,
        "transactions": _list_of(decode_hash),
        "uncles": _list_of(decode_hash),
        "withdrawals": _list_of(
            _object(
                (),
                {
                    "index": decode_quantity,
                    "validatorIndex": decode_quantity,
                    "address": decode_address,
                    "amount": decode_quantity,
                },
            )
        ),
    },
)


def block_not_found(block: str) -> BlockNotFoundError:
    return BlockNotFoundError(f"the node has no block {block}")
