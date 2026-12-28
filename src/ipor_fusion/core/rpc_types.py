"""The shapes `RpcClient` takes and returns, keyed as on the JSON-RPC wire.

A chain may send more fields than a shape lists; they are passed on.
"""

from __future__ import annotations

from typing import NotRequired, TypeAlias, TypedDict

from eth_typing import ChecksumAddress
from hexbytes import HexBytes

#: A block number, a tag (``"latest"``, ``"finalized"``, ...), or a block hash
#: (32 bytes, or its 0x hex).
BlockId: TypeAlias = int | str | bytes

# Functional syntax, here and below, because ``from`` is a keyword.
CallParams = TypedDict(
    "CallParams",
    {
        "from": NotRequired[ChecksumAddress],
        "to": NotRequired[ChecksumAddress | None],
        "data": NotRequired[bytes | str],
        "value": NotRequired[int],
        "gas": NotRequired[int],
    },
)


class LogFilter(TypedDict):
    """``topics`` holds, per position, one topic, a list of alternatives, or
    ``None`` for any."""

    address: list[ChecksumAddress]
    topics: NotRequired[list[str | list[str] | None]]
    fromBlock: NotRequired[int | str]
    toBlock: NotRequired[int | str]


class RpcLog(TypedDict):
    """A pending log has no block, transaction or index yet."""

    address: ChecksumAddress
    topics: list[HexBytes]
    data: HexBytes
    blockNumber: int
    blockHash: HexBytes
    transactionHash: HexBytes
    transactionIndex: int
    logIndex: int
    removed: NotRequired[bool]


class RpcBlock(TypedDict):
    """``transactions`` holds hashes. A pending block has no number or hash."""

    number: int
    hash: HexBytes
    parentHash: HexBytes
    timestamp: int
    gasLimit: int
    gasUsed: int
    miner: ChecksumAddress
    extraData: NotRequired[HexBytes]
    transactions: list[HexBytes]
    baseFeePerGas: NotRequired[int]


RpcTransaction = TypedDict(
    "RpcTransaction",
    {
        "hash": HexBytes,
        "blockNumber": int | None,
        "blockHash": HexBytes | None,
        "from": ChecksumAddress,
        "to": ChecksumAddress | None,
        "input": HexBytes,
        "value": int,
        "nonce": int,
        "gas": int,
    },
)

RpcReceipt = TypedDict(
    "RpcReceipt",
    {
        "transactionHash": HexBytes,
        "blockNumber": int,
        "blockHash": HexBytes,
        "from": ChecksumAddress,
        "to": ChecksumAddress | None,
        "contractAddress": ChecksumAddress | None,
        "gasUsed": int,
        "effectiveGasPrice": int,
        "status": int,
        "logs": list[RpcLog],
    },
)
