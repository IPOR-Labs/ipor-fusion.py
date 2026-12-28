"""The shapes `RpcClient` takes and returns, keyed as on the JSON-RPC wire.

A chain may send more fields than a shape lists; they are passed on.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import NotRequired, TypeAlias, TypedDict

from eth_typing import BlockNumber, ChecksumAddress
from hexbytes import HexBytes

from ipor_fusion.types import ChainId, Nonce, Timestamp, Wei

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


class AccessListEntry(TypedDict):
    address: ChecksumAddress
    storageKeys: Sequence[bytes | str]


# What a signer takes. `Web3Context.build_transaction` fills the EIP-1559 fields.
TransactionParams = TypedDict(
    "TransactionParams",
    {
        "from": ChecksumAddress,
        "to": ChecksumAddress,
        "data": bytes | str,
        "value": int,
        "nonce": Nonce,
        "gas": int,
        "gasPrice": int,
        "maxFeePerGas": int,
        "maxPriorityFeePerGas": int,
        "chainId": ChainId,
        "type": int | str,
        "accessList": Sequence[AccessListEntry],
    },
    total=False,
)


class LogFilter(TypedDict):
    """``topics`` holds, per position, one topic, a list of alternatives, or
    ``None`` for any."""

    address: list[ChecksumAddress]
    topics: NotRequired[Sequence[str | Sequence[str] | None]]
    fromBlock: NotRequired[int | str]
    toBlock: NotRequired[int | str]


class RpcLog(TypedDict):
    """A pending log has no block, transaction or index yet."""

    address: ChecksumAddress
    topics: list[HexBytes]
    data: HexBytes
    blockNumber: BlockNumber
    blockHash: HexBytes
    transactionHash: HexBytes
    transactionIndex: int
    logIndex: int
    removed: NotRequired[bool]


class RpcBlock(TypedDict):
    """``transactions`` holds hashes. A pending block has no number or hash."""

    number: BlockNumber
    hash: HexBytes
    parentHash: HexBytes
    timestamp: Timestamp
    gasLimit: int
    gasUsed: int
    miner: ChecksumAddress
    extraData: NotRequired[HexBytes]
    transactions: list[HexBytes]
    baseFeePerGas: NotRequired[Wei]


RpcTransaction = TypedDict(
    "RpcTransaction",
    {
        "hash": HexBytes,
        "blockNumber": BlockNumber | None,
        "blockHash": HexBytes | None,
        "from": ChecksumAddress,
        "to": ChecksumAddress | None,
        "input": HexBytes,
        "value": Wei,
        "nonce": Nonce,
        "gas": int,
    },
)

RpcReceipt = TypedDict(
    "RpcReceipt",
    {
        "transactionHash": HexBytes,
        "blockNumber": BlockNumber,
        "blockHash": HexBytes,
        "from": ChecksumAddress,
        "to": ChecksumAddress | None,
        "contractAddress": ChecksumAddress | None,
        "gasUsed": int,
        "effectiveGasPrice": Wei,
        "status": int,
        "logs": list[RpcLog],
    },
)
