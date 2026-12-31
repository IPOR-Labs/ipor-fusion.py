"""Offline tests for reading a crosschain market whose executors or fuses do not
all fit the SDK: the topology is reported, and only the building of a lane, and
so of a transaction, is refused."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import pytest
from _fake_rpc import FakeRpc
from eth_abi import encode
from eth_utils import function_signature_to_4byte_selector as selector
from eth_utils import to_checksum_address
from hypothesis import given, settings
from hypothesis import strategies as st

from ipor_fusion import CrosschainDiscoveryError
from ipor_fusion.core import rpc_codec
from ipor_fusion.core.context import Web3Context
from ipor_fusion.crosschain import (
    CcipLane,
    CcipRouteConfig,
    CrosschainTransportKind,
    LaneFuseCandidates,
    LaneFuses,
    StargateLane,
    discover_deployment,
    open_lane,
    open_lanes,
)
from ipor_fusion.crosschain.fuses import CrosschainSubstrateLib
from ipor_fusion.errors import ContractRevertError, RpcResponseError
from ipor_fusion.types import ZERO_ADDRESS, ChainId


def _address(number: int):
    return to_checksum_address(number.to_bytes(20, "big"))


VAULT = _address(0xAA01)
OTHER_VAULT = _address(0xAA02)
REMOTE_VAULT = _address(0xAA03)
FACTORY = _address(0xAA04)
ASSET = _address(0xAA05)
KEY = _address(0xAA06)
POOL = _address(0xAA07)
MARKET = 54
BASE = ChainId(8453)
ARBITRUM = ChainId(42161)
CLAIM = "enter((address,uint256))"
STARGATE = CrosschainTransportKind.STARGATE_LAYERZERO
CCIP = CrosschainTransportKind.CHAINLINK_CCIP
LANE_CLASSES = {STARGATE: StargateLane, CCIP: CcipLane}

#: Executor flavors and the transport each one must be read as.
FLAVORS = {
    "stargate": STARGATE,
    "ccip": CCIP,
    # Answers MANAGER() and ASSET() only, as a third-party executor does.
    "bare": None,
    # Names a transport of its own; the Stargate getter must not override that.
    "another_kind": None,
}
MANAGERS = {"own": VAULT, "foreign": OTHER_VAULT, "silent": None}


@dataclass(frozen=True)
class Executor:
    address: str
    flavor: str
    manager: str = "own"
    spokes: tuple[ChainId, ...] = (BASE,)

    def answers(self) -> dict[bytes, bytes]:
        answers = {selector("ASSET()"): encode(["address"], [ASSET])}
        if MANAGERS[self.manager] is not None:
            answers[selector("MANAGER()")] = encode(
                ["address"], [MANAGERS[self.manager]]
            )
        if self.flavor == "bare":
            return answers
        for getter, value in (
            ("FACTORY()", FACTORY),
            ("BALANCE_PROPOSER()", KEY),
            ("BALANCE_APPROVER()", KEY),
        ):
            answers[selector(getter)] = encode(["address"], [value])
        if self.flavor == "ccip":
            answers[selector("transportKind()")] = encode(["uint8"], [2])
            route = CcipRouteConfig(1, self.address, ZERO_ADDRESS, 1, 1, 1, True)
            answers[selector("ccipRoute(uint256)")] = encode(
                ["(uint64,address,address,uint96,uint96,uint256,bool)"],
                [route.as_tuple()],
            )
            answers[selector("DECIMAL_CONVERSION_RATE()")] = encode(["uint256"], [1])
            return answers
        if self.flavor == "another_kind":
            answers[selector("transportKind()")] = encode(["uint8"], [7])
        answers[selector("STARGATE_POOL()")] = encode(["address"], [POOL])
        return answers


@dataclass(frozen=True)
class Chain:
    """The hub as granted: executors, fuses as (address, enter signature)."""

    executors: Sequence[Executor] = ()
    fuses: Sequence[tuple[str, str]] = ()
    remote_spokes: tuple[ChainId, ...] = (BASE,)
    #: ``(executor, selector)`` pairs the node answers with a rate limit.
    limited: set[tuple[str, bytes]] = field(default_factory=set)
    #: ``(executor, selector)`` pairs answered with other bytes.
    overrides: dict[tuple[str, bytes], bytes] = field(default_factory=dict)

    def context(self) -> Web3Context:
        return Web3Context(_Rpc(self), ChainId(1))


class _Rpc(FakeRpc):
    def __init__(self, chain: Chain) -> None:
        super().__init__(chain_id=1, block=100, timestamp=1, handler=self._view)
        self.chain = chain
        self.executors = {e.address: e for e in chain.executors}

    def request(self, method: str, params: Sequence[object]) -> object:
        if method == "eth_call":
            tx = params[0]
            assert isinstance(tx, dict)
            data = bytes.fromhex(str(tx.get("data") or tx.get("input"))[2:])
            if (to_checksum_address(str(tx["to"])), data[:4]) in self.chain.limited:
                error = {"code": -32005, "message": "rate limit exceeded"}
                return rpc_codec.unwrap(
                    {"jsonrpc": "2.0", "id": 1, "error": error}, 1, executes=True
                )
        return super().request(method, params)

    def _answer(self, method: str, params: Sequence[object]) -> object:
        if method == "eth_getCode":
            address = to_checksum_address(str(params[0]))
            return "0x" + selector(dict(self.chain.fuses)[address]).hex()
        return super()._answer(method, params)

    def _view(self, to: str, data: bytes) -> bytes:
        to, probe = to_checksum_address(to), data[:4]
        chain = self.chain
        if (to, probe) in chain.overrides:
            return chain.overrides[to, probe]
        if to == VAULT and probe == selector("getMarketSubstrates(uint256)"):
            grants = [
                CrosschainSubstrateLib.executor_substrate(e.address)
                for e in chain.executors
            ] + [
                CrosschainSubstrateLib.remote_vault_substrate(spoke, REMOTE_VAULT)
                for spoke in chain.remote_spokes
            ]
            return encode(["bytes32[]"], [grants])
        if to == VAULT and probe == selector("getFuses()"):
            return encode(["address[]"], [[address for address, _ in chain.fuses]])
        if probe == selector("MARKET_ID()") and to in dict(chain.fuses):
            return encode(["uint256"], [MARKET])
        executor = self.executors.get(to)
        if executor is not None:
            if (
                probe == selector("hasDispatcher(uint256)")
                and executor.flavor != "bare"
            ):
                spoke = int.from_bytes(data[4:], "big")
                return encode(["bool"], [spoke in executor.spokes])
            if probe in executor.answers():
                return executor.answers()[probe]
        raise ContractRevertError("execution reverted")


def _fuses(**counts: int) -> list[tuple[str, str]]:
    """``counts`` fuses per role name, e.g. ``stargate_supply=2``."""
    signatures = {
        "stargate_supply": StargateLane.supply_fuse_cls._ENTER,
        "stargate_command": StargateLane.command_fuse_cls._ENTER,
        "ccip_supply": CcipLane.supply_fuse_cls._ENTER,
        "ccip_command": CcipLane.command_fuse_cls._ENTER,
        "claim": CLAIM,
    }
    return [
        (_address(0xF000 + 16 * index + copy), signature)
        for index, (name, signature) in enumerate(signatures.items())
        for copy in range(counts.get(name, 0))
    ]


def _of(fuses: Sequence[tuple[str, str]], signature: str) -> tuple[str, ...]:
    return tuple(address for address, found in fuses if found == signature)


def _spoke_contexts(*spokes: ChainId) -> dict[ChainId, Web3Context]:
    return {
        spoke: Web3Context(
            FakeRpc(chain_id=spoke, block=1, timestamp=1, handler=lambda to, data: b""),
            spoke,
        )
        for spoke in spokes
    }


FULL = {"stargate_supply": 1, "stargate_command": 1, "claim": 1}
GOOD = _address(0xE001)
ODD = _address(0xE002)


class TestReading:
    @pytest.mark.parametrize("flavor", ["bare", "another_kind"])
    def test_an_unknown_transport_is_reported_and_the_rest_is_read(self, flavor):
        chain = Chain(
            executors=[Executor(GOOD, "stargate"), Executor(ODD, flavor)],
            fuses=_fuses(**FULL),
        )
        deployment = discover_deployment(chain.context(), VAULT, MARKET)
        good, odd = deployment.executors
        assert good.fuses is not None and good.problems == ()
        assert (odd.address, odd.transport_kind, odd.fuses) == (ODD, None, None)
        assert (odd.manager, odd.asset, odd.fuse_candidates) == (VAULT, ASSET, None)
        assert "unknown transport" in odd.problems
        if flavor == "bare":
            assert (odd.factory, odd.balance_proposer, odd.spoke_chain_ids) == (
                None,
                None,
                (),
            )
            assert odd.unread == (
                "FACTORY()",
                "BALANCE_PROPOSER()",
                "BALANCE_APPROVER()",
                "hasDispatcher(uint256)",
            )
        lanes = open_lanes(
            chain.context(), _spoke_contexts(BASE), deployment=deployment
        )
        assert [lane.executor_address for lane in lanes] == [GOOD]

    def test_an_executor_of_another_vault_is_reported(self):
        chain = Chain(
            executors=[Executor(ODD, "stargate", manager="foreign")],
            fuses=_fuses(**FULL),
        )
        deployment = discover_deployment(chain.context(), VAULT, MARKET)
        (info,) = deployment.executors
        assert (info.manager, info.fuses) == (OTHER_VAULT, None)
        assert info.problems == (f"managed by {OTHER_VAULT}, not {VAULT}",)
        with pytest.raises(CrosschainDiscoveryError, match="0 STARGATE_LAYERZERO"):
            deployment.executor(STARGATE)
        assert (
            open_lanes(chain.context(), _spoke_contexts(BASE), deployment=deployment)
            == []
        )

    def test_two_supply_fuses_are_listed(self):
        fuses = _fuses(ccip_supply=2, ccip_command=1, claim=1)
        chain = Chain(executors=[Executor(GOOD, "ccip")], fuses=fuses)
        deployment = discover_deployment(chain.context(), VAULT, MARKET)
        (info,) = deployment.executors
        supplies = _of(fuses, CcipLane.supply_fuse_cls._ENTER)
        assert info.fuses is None
        assert info.fuse_candidates == LaneFuseCandidates(
            supplies,
            _of(fuses, CcipLane.command_fuse_cls._ENTER),
            _of(fuses, CLAIM),
        )
        assert deployment.executor(CCIP) == info

    def test_no_supply_or_command_fuse_is_reported(self):
        chain = Chain(executors=[Executor(GOOD, "stargate")], fuses=_fuses(claim=1))
        (info,) = discover_deployment(chain.context(), VAULT, MARKET).executors
        assert info.fuses is None
        assert info.problems == ("no supply, command fuse on market 54",)

    def test_an_answer_that_does_not_decode_is_unread(self):
        junk = b"\xff" * 32
        chain = Chain(
            executors=[Executor(GOOD, "stargate")],
            fuses=_fuses(**FULL),
            overrides={(GOOD, selector("FACTORY()")): junk},
        )
        (info,) = discover_deployment(chain.context(), VAULT, MARKET).executors
        assert (info.factory, info.unread) == (None, ("FACTORY()",))

    @pytest.mark.parametrize(
        "getter",
        [
            "transportKind()",
            "STARGATE_POOL()",
            "MANAGER()",
            "ASSET()",
            "FACTORY()",
            "BALANCE_PROPOSER()",
            "BALANCE_APPROVER()",
            "hasDispatcher(uint256)",
        ],
    )
    def test_a_rate_limit_is_never_an_unknown(self, getter):
        chain = Chain(
            executors=[Executor(GOOD, "stargate")],
            fuses=_fuses(**FULL),
            limited={(GOOD, selector(getter))},
        )
        with pytest.raises(RpcResponseError, match="rate limit"):
            discover_deployment(chain.context(), VAULT, MARKET)


class TestBuilding:
    def _ambiguous(self):
        fuses = _fuses(stargate_supply=2, stargate_command=1, claim=1)
        chain = Chain(executors=[Executor(GOOD, "stargate")], fuses=fuses)
        supplies = _of(fuses, StargateLane.supply_fuse_cls._ENTER)
        chosen = LaneFuses(
            supplies[1],
            _of(fuses, StargateLane.command_fuse_cls._ENTER)[0],
            _of(fuses, CLAIM)[0],
        )
        deployment = discover_deployment(chain.context(), VAULT, MARKET)
        return chain, deployment, supplies, chosen

    def test_neither_of_two_fuses_is_picked(self):
        chain, deployment, supplies, _ = self._ambiguous()
        with pytest.raises(CrosschainDiscoveryError) as from_lanes:
            open_lanes(chain.context(), _spoke_contexts(BASE), deployment=deployment)
        with pytest.raises(CrosschainDiscoveryError) as from_lane:
            open_lane(
                chain.context(),
                _spoke_contexts(BASE)[BASE],
                executor=GOOD,
                market_id=MARKET,
            )
        for raised in (from_lanes, from_lane):
            assert all(supply in str(raised.value) for supply in supplies)

    def test_named_fuses_are_used(self):
        chain, deployment, _, chosen = self._ambiguous()
        contexts = _spoke_contexts(BASE)
        (lane,) = open_lanes(
            chain.context(),
            contexts,
            deployment=deployment,
            fuses={GOOD.lower(): chosen},
        )
        assert lane.fuses == chosen
        assert (
            open_lane(
                chain.context(),
                contexts[BASE],
                executor=GOOD,
                market_id=MARKET,
                fuses=chosen,
            ).fuses
            == chosen
        )

    @pytest.mark.parametrize(
        "executor",
        [
            Executor(ODD, "bare"),
            Executor(ODD, "stargate", manager="foreign"),
            Executor(ODD, "stargate", manager="silent"),
        ],
    )
    def test_named_fuses_do_not_open_what_is_refused(self, executor):
        chain = Chain(executors=[executor], fuses=_fuses(**FULL))
        deployment = discover_deployment(chain.context(), VAULT, MARKET)
        chosen = LaneFuses(*(address for address, _ in chain.fuses))
        with pytest.raises(CrosschainDiscoveryError, match=f"fuses given for {ODD}"):
            open_lanes(
                chain.context(),
                _spoke_contexts(BASE),
                deployment=deployment,
                fuses={ODD: chosen},
            )

    def test_fuses_for_an_executor_outside_the_deployment_raise(self):
        chain = Chain(executors=[Executor(GOOD, "stargate")], fuses=_fuses(**FULL))
        deployment = discover_deployment(chain.context(), VAULT, MARKET)
        chosen = LaneFuses(*(address for address, _ in chain.fuses))
        with pytest.raises(CrosschainDiscoveryError, match=f"fuses given for {ODD}"):
            open_lanes(
                chain.context(),
                _spoke_contexts(BASE),
                deployment=deployment,
                fuses={ODD: chosen},
            )

    def test_a_skipped_executor_is_logged(self, caplog):
        chain = Chain(executors=[Executor(ODD, "bare")])
        deployment = discover_deployment(chain.context(), VAULT, MARKET)
        assert open_lanes(chain.context(), {}, deployment=deployment) == []
        assert ODD in caplog.text and "unknown transport" in caplog.text


ROLE_COUNTS = st.fixed_dictionaries(
    {
        name: st.integers(0, 2)
        for name in (
            "stargate_supply",
            "stargate_command",
            "ccip_supply",
            "ccip_command",
            "claim",
        )
    }
)
SPOKES = st.sampled_from([(), (BASE,), (ARBITRUM,), (BASE, ARBITRUM)])
EXECUTOR_SHAPES = st.tuples(
    st.sampled_from(list(FLAVORS)), st.sampled_from(list(MANAGERS)), SPOKES
)


@settings(max_examples=200)
@given(
    shapes=st.lists(EXECUTOR_SHAPES, max_size=4),
    repeated=st.booleans(),
    counts=ROLE_COUNTS,
    asked=SPOKES,
)
def test_every_grant_is_reported_once_and_only_sound_lanes_open(
    shapes, repeated, counts, asked
):
    executors = [
        Executor(_address(0xE100 + index), flavor, manager, spokes)
        for index, (flavor, manager, spokes) in enumerate(shapes)
    ]
    fuses = _fuses(**counts)
    chain = Chain(
        executors=executors + (executors[:1] if repeated else []),
        fuses=fuses,
        remote_spokes=(BASE, ARBITRUM),
    )
    deployment = discover_deployment(chain.context(), VAULT, MARKET)

    assert [i.address for i in deployment.executors] == [e.address for e in executors]
    sound: dict[str, LaneFuses] = {}
    blocked = False
    lanes_expected = []
    for executor, info in zip(executors, deployment.executors, strict=True):
        kind = FLAVORS[executor.flavor]
        assert info.transport_kind == kind
        assert info.manager == MANAGERS[executor.manager]
        assert info.asset == ASSET
        usable = kind is not None and executor.manager == "own"
        found = None
        if kind is not None:
            lane_class = LANE_CLASSES[kind]
            found = LaneFuseCandidates(
                _of(fuses, lane_class.supply_fuse_cls._ENTER),
                _of(fuses, lane_class.command_fuse_cls._ENTER),
                _of(fuses, CLAIM),
            )
        assert info.fuse_candidates == found
        one_each = found is not None and all(
            len(role) == 1 for role in (found.supply, found.command, found.claim)
        )
        expected = None
        if usable and one_each:
            assert found is not None
            expected = LaneFuses(found.supply[0], found.command[0], found.claim[0])
        assert info.fuses == expected
        assert bool(info.problems) == (expected is None or bool(info.unread))
        served = [s for s in executor.spokes if s in asked] if usable else []
        if served and expected is None:
            blocked = True
        elif served:
            sound[executor.address] = expected
            lanes_expected += [(executor.address, s) for s in served]

    contexts = _spoke_contexts(*asked)
    if blocked:
        with pytest.raises(CrosschainDiscoveryError):
            open_lanes(chain.context(), contexts, deployment=deployment)
        return
    lanes = open_lanes(chain.context(), contexts, deployment=deployment)
    assert [(lane.executor_address, lane.spoke_chain_id) for lane in lanes] == (
        lanes_expected
    )
    assert all(lane.fuses == sound[lane.executor_address] for lane in lanes)
