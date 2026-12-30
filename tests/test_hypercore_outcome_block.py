"""The block a context names is the block the outcome readers read."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import pytest
from _fake_rpc import FakeRpc
from eth_abi import encode
from eth_utils import to_checksum_address
from hypothesis import example, given, settings
from hypothesis import strategies as st
from test_hypercore_readers import READER, _pending_state_raw

from ipor_fusion import MULTICALL3_ADDRESS, NullCache, Web3Context
from ipor_fusion.core.rpc_types import BlockId
from ipor_fusion.errors import ContractRevertError
from ipor_fusion.hypercore import (
    read_hypercore_evm_exit_ceiling,
    read_hypercore_transfer_outcome,
    read_hypercore_transfer_snapshot,
)
from ipor_fusion.readers.hypercore import (
    CORE_USER_EXISTS_PRECOMPILE,
    SPOT_BALANCE_PRECOMPILE,
)
from ipor_fusion.types import ChainId

VAULT = to_checksum_address("0x" + "11" * 20)
USDC = to_checksum_address("0x" + "22" * 20)

HEAD = 1_000
TAGS = {"earliest": 5, "finalized": 800, "safe": 850, "latest": HEAD}
BY_HASH = 700


def _handler(to: str, data: bytes) -> bytes:
    if to == MULTICALL3_ADDRESS:  # the block read: this node does not say
        raise ContractRevertError("not implemented")
    if to == CORE_USER_EXISTS_PRECOMPILE:
        return encode(["bool"], [True])
    if to == SPOT_BALANCE_PRECOMPILE:
        return encode(["uint64"] * 3, [1, 0, 0])
    if to == VAULT and data[:4] == bytes.fromhex("38d52e0f"):  # asset()
        return encode(["address"], [USDC])
    if to == VAULT and len(data) > 36:  # the UniversalReader read
        return _pending_state_raw(pending=False, settled=True)
    return encode(["uint256"], [5])


class _Node(FakeRpc):
    """A chain whose tags and hashes name blocks below the head; records the
    block of every request."""

    def __init__(self) -> None:
        super().__init__(chain_id=999, block=HEAD, timestamp=1, handler=_handler)
        self.asked: list[str] = []
        self.read_at: set[object] = set()

    def request(self, method: str, params: Sequence[object]) -> object:
        if method == "eth_call":
            self.read_at.add(params[1])
        else:
            self.asked.append(method)
        if method == "eth_getBlockByNumber":
            return self._block_object() | {"number": hex(TAGS[str(params[0])])}
        if method == "eth_getBlockByHash":
            return self._block_object() | {"number": hex(BY_HASH)}
        return super().request(method, params)


def _ctx(node: _Node, block: BlockId) -> Web3Context:
    return Web3Context(node, ChainId(999), cache=NullCache()).at_block(block)


def _snapshot(ctx: Web3Context) -> int | None:
    return read_hypercore_transfer_snapshot(
        ctx, VAULT, USDC, pending_reader=READER
    ).block_number


def _outcome(ctx: Web3Context) -> int | None:
    before = read_hypercore_transfer_snapshot(
        ctx.at_block(1), VAULT, USDC, pending_reader=READER
    )
    assert isinstance(ctx.rpc, _Node)
    ctx.rpc.asked.clear()
    ctx.rpc.read_at.clear()
    return read_hypercore_transfer_outcome(
        ctx, before, "evm_to_core", pending_reader=READER
    ).after.block_number


def _exit_ceiling(ctx: Web3Context) -> int | None:
    read_hypercore_evm_exit_ceiling(ctx, VAULT, USDC)
    return None


READERS: list[Callable[[Web3Context], int | None]] = [
    _snapshot,
    _outcome,
    _exit_ceiling,
]


def _check(
    read: Callable[[Web3Context], int | None],
    named: BlockId,
    number: int,
    read_at: str,
    asked: list[str],
) -> None:
    node = _Node()

    reported = read(_ctx(node, named))

    assert node.read_at == {read_at}
    assert node.asked == asked
    assert reported in (None, number)


@pytest.mark.parametrize("read", READERS)
@pytest.mark.parametrize("tag", ["earliest", "finalized", "safe"])
def test_a_tag_is_resolved_once_to_the_block_it_names(
    read: Callable[[Web3Context], int | None], tag: str
) -> None:
    number = TAGS[tag]
    _check(read, tag, number, hex(number), ["eth_getBlockByNumber"])


@pytest.mark.parametrize("read", READERS)
@settings(derandomize=True, max_examples=25, deadline=None)
@given(digest=st.binary(min_size=32, max_size=32), as_text=st.booleans())
@example(digest=bytes(32), as_text=False)
@example(digest=b"\xab" * 32, as_text=True)
def test_a_hash_is_read_by_identity(
    read: Callable[[Web3Context], int | None], digest: bytes, as_text: bool
) -> None:
    text = "0x" + digest.hex()
    _check(
        read,
        text if as_text else digest,
        BY_HASH,
        text,
        ["eth_getBlockByHash"],
    )


@pytest.mark.parametrize("read", READERS)
@pytest.mark.parametrize("number", [2, HEAD])
def test_a_number_is_read_without_a_request(
    read: Callable[[Web3Context], int | None], number: int
) -> None:
    _check(read, number, number, hex(number), [])


@pytest.mark.parametrize("read", READERS)
@pytest.mark.parametrize("tag", ["latest", "pending"])
def test_latest_and_pending_read_the_latest_mined_block(
    read: Callable[[Web3Context], int | None], tag: str
) -> None:
    _check(read, tag, HEAD, hex(HEAD), ["eth_blockNumber"])
