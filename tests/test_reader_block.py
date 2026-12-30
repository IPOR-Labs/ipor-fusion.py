"""The readers say which block their batches ran in, not only which was asked."""

from __future__ import annotations

import itertools
from collections.abc import Sequence

import pytest
from _fake_rpc import FakeRpc
from eth_abi import encode
from eth_utils import function_signature_to_4byte_selector
from test_crosschain_lane import _ccip_lane, _sel, _stargate_lane
from test_hypercore_outcome_block import USDC, VAULT, _handler
from test_hypercore_readers import (
    BALANCE_FUSE,
    MARKET,
    READER,
    _vault_state_handler,
)
from test_hypercore_readers import VAULT as STATE_VAULT

from ipor_fusion import NullCache, Web3Context
from ipor_fusion.core.block_witness import WitnessLog
from ipor_fusion.core.context import witness_batches
from ipor_fusion.core.multicall import MULTICALL3_ADDRESS
from ipor_fusion.core.rpc_types import BlockId
from ipor_fusion.errors import ContractRevertError
from ipor_fusion.hypercore import (
    compare_hypercore_transfer,
    read_hypercore_transfer_snapshot,
    read_hypercore_vault_state,
)
from ipor_fusion.types import ChainId

_NUMBER = function_signature_to_4byte_selector("getBlockNumber()")
_TIME = function_signature_to_4byte_selector("getCurrentBlockTimestamp()")
HYPEREVM, ARBITRUM = 999, 42161
HEAD, ASKED, BY_HASH, TIMESTAMP = 1_000, 600, 700, 50_000


class _Node(FakeRpc):
    """A chain that answers each batch from ``heads`` in turn: the block the
    batch ran in, None for a batch asked at its own block, ``"silent"`` for a
    block read that reverts."""

    def __init__(
        self,
        heads: Sequence[int | str | None] = (None,),
        *,
        chain_id: int = HYPEREVM,
        handler=_handler,
    ) -> None:
        self.requests: list[str] = []
        self._heads = itertools.cycle(heads)
        self._asked_block = HEAD
        self._chain = handler
        super().__init__(
            chain_id=chain_id,
            block=HEAD,
            timestamp=TIMESTAMP,
            handler=self._dispatch,
        )

    def _dispatch(self, to: str, data: bytes) -> bytes:
        if to != MULTICALL3_ADDRESS or data[:4] not in (_NUMBER, _TIME):
            return self._chain(to, data)
        head = next(self._heads)
        if head == "silent":
            raise ContractRevertError("not implemented")
        if data[:4] == _TIME:
            return encode(["uint256"], [TIMESTAMP if head is None else head])
        return encode(["uint256"], [self._asked_block if head is None else head])

    def request(self, method: str, params: Sequence[object]) -> object:
        self.requests.append(method)
        if method == "eth_call":
            block = str(params[1])
            self._asked_block = (
                BY_HASH
                if len(block) == 66
                else int(block, 16)
                if block.startswith("0x")
                else HEAD
            )
        if method == "eth_getBlockByHash":
            return self._block_object() | {"number": hex(BY_HASH)}
        return super().request(method, params)


def _ctx(node: _Node, block: BlockId, chain_id: int = HYPEREVM) -> Web3Context:
    return Web3Context(node, ChainId(chain_id), cache=NullCache()).at_block(block)


def _snapshot(node: _Node, block: BlockId):
    return read_hypercore_transfer_snapshot(
        _ctx(node, block), VAULT, USDC, pending_reader=READER
    )


@pytest.mark.parametrize("block", [ASKED, "0x" + "ab" * 32])
def test_an_honest_node_gives_the_block_asked_for(block):
    snapshot = _snapshot(_Node(), block)

    assert snapshot.block_number == (ASKED if block == ASKED else BY_HASH)
    assert snapshot.block_witness is not None
    assert snapshot.block_witness.status == "agrees"


@pytest.mark.parametrize("block", [ASKED, "0x" + "ab" * 32])
def test_a_snapshot_reports_the_block_that_answered(block):
    snapshot = _snapshot(_Node([HEAD]), block)

    assert snapshot.block_number == HEAD
    witness = snapshot.block_witness
    assert witness is not None and witness.status == "differs"
    assert witness.block == (ASKED if block == ASKED else BY_HASH)


def test_a_silent_block_read_keeps_the_number_asked_for_and_says_so():
    snapshot = _snapshot(_Node(["silent"]), ASKED)

    assert snapshot.block_number == ASKED
    assert snapshot.block_witness is not None
    assert snapshot.block_witness.status == "not_checked"


def test_two_snapshots_answered_from_the_same_head_are_not_a_transfer():
    node = _Node([HEAD])
    before, after = _snapshot(node, ASKED), _snapshot(node, ASKED + 5)

    with pytest.raises(ValueError, match="later block"):
        compare_hypercore_transfer(before, after, "evm_to_core")


def test_snapshots_answered_from_an_advancing_head_compare_by_the_real_blocks():
    node = _Node([HEAD, HEAD + 3])
    before, after = _snapshot(node, ASKED), _snapshot(node, ASKED)

    outcome = compare_hypercore_transfer(before, after, "evm_to_core")

    assert (outcome.before.block_number, outcome.after.block_number) == (
        HEAD,
        HEAD + 3,
    )


# ── LaneHubState ────────────────────────────────────────────────────────────


def _lane_handler(probe):
    word = encode(["uint256"], [1])

    def handler(_to: str, data: bytes) -> bytes:
        if data[:4] == _sel(probe.has_active_command()):
            if probe.__class__.__name__.startswith("Stargate"):
                return encode(
                    ["bool", "bool", "bool", "uint8", "bytes32", "uint64", "uint64"],
                    [True, False, False, 1, bytes(32), 0, 0],
                )
            return encode(["bytes32"], [bytes(32)])
        return word

    return handler


def _hub_state(factory, block: BlockId, heads, chain_id: int = 1):
    node = _Node(heads, chain_id=chain_id, handler=_lane_handler(factory()))
    hub = _ctx(node, block, chain_id)
    spoke = _ctx(node, "latest")
    state = factory(hub_ctx=hub, spoke_ctx=spoke).read_hub_state()
    return state, node


_LANES = [_stargate_lane, _ccip_lane]


@pytest.mark.parametrize("factory", _LANES)
@pytest.mark.parametrize(
    ("head", "block_number", "status"),
    [
        (None, ASKED, "agrees"),
        (HEAD, HEAD, "differs"),
        ("silent", ASKED, "not_checked"),
    ],
)
def test_the_hub_state_names_the_block_it_was_read_at(
    factory, head, block_number, status
):
    state, node = _hub_state(factory, ASKED, [head])

    assert state.block_number == block_number
    assert state.block_witness is not None
    assert state.block_witness.status == status
    assert node.requests == ["eth_call"]


@pytest.mark.parametrize(
    ("head", "block_number"), [(None, BY_HASH), (HEAD, HEAD), ("silent", None)]
)
def test_a_hash_hub_has_nothing_to_compare_with(head, block_number):
    state, node = _hub_state(_ccip_lane, "0x" + "ab" * 32, [head])

    assert state.block_number == block_number
    assert state.block_witness is None
    assert node.requests == ["eth_call"]


@pytest.mark.parametrize(
    ("head", "block_number"), [(None, HEAD), (TIMESTAMP + 9, None), ("silent", HEAD)]
)
def test_an_orbit_hub_compares_the_time_and_derives_no_number(head, block_number):
    state, node = _hub_state(_ccip_lane, "latest", [head], ARBITRUM)

    assert state.block_number == block_number
    assert state.block_witness is not None
    assert state.block_witness.measure == "timestamp"
    assert node.requests == ["eth_getBlockByNumber", "eth_call"]


def test_an_orbit_hub_at_a_number_reads_no_header_and_says_nothing():
    state, node = _hub_state(_ccip_lane, ASKED, [None], ARBITRUM)

    assert (state.block_number, state.block_witness) == (ASKED, None)
    assert node.requests == ["eth_call"]


def test_hub_states_of_different_blocks_stay_equal():
    first, _ = _hub_state(_ccip_lane, ASKED, [None])
    second, _ = _hub_state(_ccip_lane, ASKED + 1, [None])

    assert first == second and first.block_number != second.block_number


# ── HyperCore vault state: several batches ──────────────────────────────────


def _vault_state(ctx: Web3Context):
    return read_hypercore_vault_state(
        ctx, STATE_VAULT, BALANCE_FUSE, MARKET, pending_reader=READER
    )


def _state_node(heads) -> _Node:
    return _Node(heads, handler=_vault_state_handler(xyz_value=0))


@pytest.mark.parametrize(
    ("heads", "status"),
    [
        ([None], "agrees"),
        ([HEAD], "differs"),
        ([None, None, HEAD], "differs"),
        (["silent"], "not_checked"),
    ],
)
def test_the_vault_state_says_whether_all_its_batches_ran_at_the_block(heads, status):
    node = _state_node(heads)

    state = _vault_state(_ctx(node, ASKED))

    assert state.block_witness is not None
    assert state.block_witness.status == status
    assert node.requests.count("eth_call") == 4  # three batches, one substrate read


def test_a_vault_state_at_a_tag_has_nothing_to_compare_with():
    assert _vault_state(_ctx(_state_node([None]), "latest")).block_witness is None


def test_the_batches_of_a_vault_state_also_count_for_the_wider_read():
    wider = WitnessLog("number", ASKED, ASKED)
    ctx = _ctx(_state_node([None, None, HEAD]), ASKED)
    witness_batches(ctx, wider)

    _vault_state(ctx)

    assert wider.report().status == "differs"
    assert wider.report().highest == HEAD
