"""A node can answer a pinned read from the state of another block without an
error: every batch of `fetch_vault_data`, `validate_vault` and
`preflight_execute` asks Multicall3 which block it ran in."""

import ast
import itertools
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace

import pytest
from _fake_rpc import FakeRpc
from _multicall import decode_aggregate3, is_aggregate3
from eth_abi import encode
from eth_utils import function_signature_to_4byte_selector, to_checksum_address
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_validation import State
from test_vault_data_degraded_reads import _handler, _storage
from test_vault_info_fetched_golden import BLOCK, TIMESTAMP, VAULT

import ipor_fusion.core.block_witness as block_witness_module
from ipor_fusion import (
    AaveV3SupplyFuse,
    BalanceFuse,
    BlockWitness,
    NullCache,
    PlasmaVault,
    Web3Context,
    build_vault_info_json,
    fetch_vault_data,
    preflight_execute,
    validate_vault,
)
from ipor_fusion.chains import SUPPORTED_CHAIN_IDS
from ipor_fusion.core.block_witness import BLOCK_NUMBER_CHAINS, BLOCK_TIME_CHAINS
from ipor_fusion.core.multicall import MULTICALL3_ADDRESS, Multicall3
from ipor_fusion.errors import ContractRevertError
from ipor_fusion.types import Amount, ChainId, FuseAddress, MarketId
from ipor_fusion.validation import validate_vault_state


def _sel(signature: str) -> bytes:
    return function_signature_to_4byte_selector(signature)


_NUMBER = _sel("getBlockNumber()")
_TIME = _sel("getCurrentBlockTimestamp()")
ETHEREUM, ARBITRUM, HYPEREVM = 1, 42161, 999
# What an Orbit chain answers as block.number: the parent chain's.
_PARENT_BLOCK = 7


class _Node(FakeRpc):
    """The fake chain with a Multicall3 that says which block a batch ran in.

    ``offsets`` is how far from the asked block each batch is served, in turn and
    repeating; ``served`` records what the batches got. ``witness`` overrides
    what the block read returns (bytes, or an exception to revert)."""

    def __init__(
        self,
        *,
        chain_id: int = ETHEREUM,
        offsets: Sequence[int] = (0,),
        witness: bytes | Exception | None = None,
        handler=_handler,
    ) -> None:
        self.served: list[int] = []
        self.requests: list[tuple[str, str]] = []
        self._offsets = itertools.cycle(offsets)
        self._witness = witness
        self._chain = handler
        self._orbit = chain_id in BLOCK_TIME_CHAINS
        super().__init__(
            chain_id=chain_id,
            block=BLOCK,
            timestamp=TIMESTAMP,
            handler=self._dispatch,
            storage=_storage(withdraw_manager_slot=True),
        )

    def _dispatch(self, to: str, data: bytes) -> bytes:
        if to != MULTICALL3_ADDRESS:
            return self._chain(to, data)
        if data[:4] not in (_NUMBER, _TIME):
            raise ContractRevertError("not implemented")
        offset = next(self._offsets)
        self.served.append(offset)
        if isinstance(self._witness, Exception):
            raise self._witness
        if self._witness is not None:
            return self._witness
        if data[:4] == _TIME:
            return encode(["uint256"], [TIMESTAMP + offset])
        number = _PARENT_BLOCK if self._orbit else BLOCK + offset
        return encode(["uint256"], [number])

    def request(self, method: str, params: Sequence[object]) -> object:
        self.requests.append((method, repr(params)))
        return super().request(method, params)


def _ctx(node: FakeRpc, chain_id: int = ETHEREUM) -> Web3Context:
    return Web3Context(node, ChainId(chain_id), cache=NullCache())


def _findings(validation) -> list:
    return [f for f in validation.findings if f.check == "inconsistent_block"]


def test_every_supported_chain_says_how_its_block_is_recognised():
    assert BLOCK_NUMBER_CHAINS | BLOCK_TIME_CHAINS == SUPPORTED_CHAIN_IDS
    assert not BLOCK_NUMBER_CHAINS & BLOCK_TIME_CHAINS


@pytest.mark.parametrize("chain_id", [ETHEREUM, ARBITRUM, HYPEREVM])
def test_an_honest_node_has_no_finding(chain_id):
    node = _Node(chain_id=chain_id)

    data = fetch_vault_data(_ctx(node, chain_id), VAULT, block=BLOCK)

    assert node.served, "the batches carried no block read"
    measure = "timestamp" if chain_id in BLOCK_TIME_CHAINS else "number"
    asked = TIMESTAMP if chain_id in BLOCK_TIME_CHAINS else BLOCK
    assert data.block_witness == BlockWitness(measure, BLOCK, asked, asked, asked)
    assert data.block_witness is not None
    assert data.block_witness.status == "agrees"
    assert not _findings(validate_vault_state(data))


def test_a_node_answering_from_later_blocks_is_named_with_the_range():
    node = _Node(chain_id=HYPEREVM, offsets=(0, 2, 7))

    data = fetch_vault_data(_ctx(node, HYPEREVM), VAULT, block=BLOCK)
    validation = validate_vault_state(data)

    (finding,) = _findings(validation)
    assert finding.severity == "warning"
    assert f"block {BLOCK}" in finding.message
    assert f"lowest {BLOCK}, highest {BLOCK + 7}" in finding.message
    assert validation.verdict == "warning"
    assert data.failed_reads == []
    assert finding.message in build_vault_info_json(data)["health_check"]["warnings"]


def test_an_orbit_node_answering_at_another_time_is_named_with_the_times():
    node = _Node(chain_id=ARBITRUM, offsets=(3,))

    data = fetch_vault_data(_ctx(node, ARBITRUM), VAULT)

    (finding,) = _findings(validate_vault_state(data))
    assert f"block {BLOCK} (timestamp {TIMESTAMP})" in finding.message
    assert f"lowest {TIMESTAMP + 3}, highest {TIMESTAMP + 3}" in finding.message


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    offsets=st.lists(
        st.sampled_from([0, 0, 0, -BLOCK, -1, 1, 2**64]), min_size=1, max_size=8
    ),
    chain_id=st.sampled_from([ETHEREUM, HYPEREVM]),
)
def test_the_finding_is_there_exactly_when_a_batch_answered_from_another_block(
    offsets, chain_id
):
    node = _Node(chain_id=chain_id, offsets=offsets)

    data = fetch_vault_data(_ctx(node, chain_id), VAULT, block=BLOCK)

    assert bool(_findings(validate_vault_state(data))) == any(node.served)
    witness = data.block_witness
    assert witness is not None
    assert witness.lowest == BLOCK + min(node.served)
    assert witness.highest == BLOCK + max(node.served)


@pytest.mark.parametrize(
    "witness",
    [ContractRevertError("no"), b"", b"\x01" * 31, b"\x01" * 64],
    ids=["reverts", "empty", "short", "long"],
)
def test_a_block_read_that_says_nothing_is_not_an_agreement(witness):
    data = fetch_vault_data(_ctx(_Node(witness=witness)), VAULT, block=BLOCK)

    assert data.block_witness == BlockWitness("number", BLOCK, BLOCK, unanswered=True)
    assert data.block_witness is not None
    assert data.block_witness.status == "not_checked"
    assert not _findings(validate_vault_state(data))


def test_a_huge_answer_is_reported_without_raising():
    huge = encode(["uint256"], [2**256 - 1])

    data = fetch_vault_data(_ctx(_Node(witness=huge)), VAULT, block=BLOCK)

    (finding,) = _findings(validate_vault_state(data))
    assert str(2**256 - 1) in finding.message


def test_without_multicall3_the_block_is_not_checked():
    class NoMulticall(FakeRpc):
        def request(self, method, params):
            if method == "eth_call":
                tx = params[0]
                assert isinstance(tx, dict)
                data = bytes.fromhex(str(tx.get("data") or tx.get("input"))[2:])
                if is_aggregate3(to_checksum_address(tx["to"]), data):
                    return "0x"
            return super().request(method, params)

    node = NoMulticall(
        chain_id=1,
        block=BLOCK,
        timestamp=TIMESTAMP,
        handler=_handler,
        storage=_storage(withdraw_manager_slot=True),
    )

    data = fetch_vault_data(_ctx(node), VAULT, block=BLOCK)

    assert data.block_witness is not None
    assert data.block_witness.status == "not_checked"
    assert not _findings(validate_vault_state(data))


@pytest.mark.parametrize("chain_id", [ETHEREUM, ARBITRUM])
@pytest.mark.parametrize("block", [None, BLOCK])
def test_the_witness_costs_no_request(chain_id, block, monkeypatch):
    def run() -> Counter:
        node = _Node(chain_id=chain_id)
        fetch_vault_data(_ctx(node, chain_id), VAULT, block=block)
        return Counter(_without_witness(request) for request in node.requests)

    with_witness = run()
    monkeypatch.setattr(block_witness_module, "witness_log", lambda *_: None)
    monkeypatch.setattr("ipor_fusion.vault_data.witness_log", lambda *_: None)

    assert run() == with_witness


def _without_witness(request: tuple[str, str]) -> tuple[str, object]:
    """An ``eth_call`` batch as its sub-calls, without the block read."""
    method, params = request
    if method != "eth_call":
        return method, params
    tx, block = ast.literal_eval(params)[:2]
    assert isinstance(tx, dict)
    data = bytes.fromhex(str(tx.get("data") or tx.get("input"))[2:])
    if not is_aggregate3(to_checksum_address(str(tx["to"])), data):
        return method, params
    calls = [
        call
        for call in decode_aggregate3(data)
        if not (call[0] == MULTICALL3_ADDRESS and call[1][:4] in (_NUMBER, _TIME))
    ]
    return method, (block, tuple(calls))


def test_a_batch_outside_a_pinned_read_sends_the_same_calldata():
    node = _Node()
    vault = PlasmaVault(VAULT)
    calls = [vault.total_assets(), vault.get_fuses()]
    multicall = Multicall3(_ctx(node).at_block(BLOCK))

    multicall.try_aggregate(calls)

    ((_, params),) = node.requests
    assert "0x" + multicall.aggregate3(calls).data.hex() in params


SENDER = to_checksum_address("0x" + "33" * 20)
MANAGER = to_checksum_address("0x" + "22" * 20)
FUSE = FuseAddress(to_checksum_address("0x" + "55" * 20))


def _preflight_chain(to: str, data: bytes) -> bytes:
    answers = {
        _sel("getAccessManagerAddress()"): encode(["address"], [MANAGER]),
        _sel("getFuses()"): encode(["address[]"], [[FUSE]]),
        _sel("MARKET_ID()"): encode(["uint256"], [1]),
        _sel("canCall(address,address,bytes4)"): encode(["bool", "uint32"], [True, 0]),
        _sel("getDependencyBalanceGraph(uint256)"): encode(["uint256[]"], [[]]),
    }
    return answers[data[:4]]


def _preflight(node: FakeRpc, monkeypatch):
    monkeypatch.setattr(
        PlasmaVault,
        "read_balance_fuses",
        lambda self, ctx: [BalanceFuse(market_id=MarketId(1), fuse=FUSE)],
    )
    action = AaveV3SupplyFuse(FUSE).supply(asset=VAULT, amount=Amount(10))
    return preflight_execute(
        _ctx(node),
        VAULT,
        [action],
        sender=SENDER,
        simulate=False,
        fuse_whitelist=False,
    )


@pytest.mark.parametrize("offset", [0, 5])
def test_preflight_names_a_batch_answered_from_another_block(offset, monkeypatch):
    node = _Node(offsets=(offset,), handler=_preflight_chain)

    result = _preflight(node, monkeypatch)

    found = [f for f in result.findings if f.check == "inconsistent_block"]
    assert node.served
    assert [f.severity for f in found] == (["warning"] if offset else [])
    assert [f.check for f in result.findings][-1] == "simulation_skipped"


@pytest.mark.parametrize("offset", [0, 5])
def test_validate_vault_checks_the_whitelist_batches_too(offset, monkeypatch):
    monkeypatch.setattr("ipor_fusion.validation.read_vault_fuse_whitelist", _batched)
    node = _Node()
    fetched = len(_served_by(node))
    node = _Node(offsets=(*[0] * fetched, offset))

    validation = validate_vault(_ctx(node), VAULT, block=BLOCK)

    assert len(node.served) == fetched + 1
    assert bool(_findings(validation)) == bool(offset)


def _served_by(node: _Node) -> list[int]:
    fetch_vault_data(_ctx(node), VAULT, block=BLOCK, metadata=False)
    return node.served


def _batched(ctx, state):
    """A whitelist read of one batch, for a chain that publishes no list."""
    Multicall3(ctx).try_aggregate([PlasmaVault(state.vault).total_assets()])


def test_a_state_without_the_witness_validates_as_before():
    state = State()
    assert not hasattr(state, "block_witness")

    validation = validate_vault_state(state)

    assert not _findings(validation)
    assert validation == validate_vault_state(replace(_WitnessedState(), **vars(state)))


@dataclass
class _WitnessedState(State):
    block_witness: BlockWitness | None = None


def test_validate_vault_takes_a_snapshot_without_the_witness(monkeypatch):
    monkeypatch.setattr(
        "ipor_fusion.validation.fetch_vault_data", lambda *_, **__: State()
    )
    monkeypatch.setattr(
        "ipor_fusion.validation.read_vault_fuse_whitelist", lambda *_: None
    )

    validation = validate_vault(_ctx(_Node()), VAULT)

    assert validation == validate_vault_state(State())
