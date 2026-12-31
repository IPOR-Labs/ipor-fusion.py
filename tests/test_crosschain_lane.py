"""Offline tests for the lanes: the transport-agnostic surface encodes what
the per-transport fuses encode, normalizes reads, and finds its own parts."""

from __future__ import annotations

from dataclasses import astuple, replace
from unittest.mock import MagicMock

import pytest
import requests
from _multicall import multicall_aware
from eth_abi import decode, encode
from eth_utils import function_signature_to_4byte_selector as selector
from eth_utils import to_checksum_address

from ipor_fusion import CrosschainDiscoveryError, IporFusionError, PlasmaVault
from ipor_fusion.core import rpc_codec
from ipor_fusion.core.multicall import MULTICALL3_ADDRESS
from ipor_fusion.crosschain import (
    LANES,
    BalanceObservation,
    CcipCrosschainDispatcher,
    CcipCrosschainExecutor,
    CcipLane,
    CcipRouteConfig,
    Command,
    CommandStatus,
    CrosschainExecutorInfo,
    CrosschainLane,
    CrosschainTransportKind,
    LaneFuseCandidates,
    LaneFuses,
    LaneHubState,
    LaneObservation,
    OptionsBuilder,
    StargateCrosschainDispatcher,
    StargateCrosschainExecutor,
    StargateLane,
    detect_transport,
    discover_deployment,
    discover_lane_fuses,
    open_lane,
    open_lanes,
)
from ipor_fusion.crosschain.fuses import (
    CcipCrosschainCommandFuse,
    CcipCrosschainSupplyFuse,
    CcipSendParams,
    CrosschainClaimFuse,
    CrosschainSubstrate,
    CrosschainSubstrateLib,
    CrosschainSubstrateType,
    StargateCrosschainCommandFuse,
    StargateCrosschainSupplyFuse,
    StargateSendParams,
)
from ipor_fusion.errors import (
    ContractRevertError,
    EmptyCallResultError,
    RpcError,
    RpcResponseError,
)
from ipor_fusion.types import ZERO_ADDRESS, Amount, ChainId

EXECUTOR = to_checksum_address("0x1d5c9d44f8d556ec7f557ae992401cc770937e6e")
VAULT = to_checksum_address("0x0Aa75BfD30Ae2d4061FF8261453b933Ab5959991")
REMOTE_VAULT = to_checksum_address("0x7411cb6ca68dfedf5a8d09146ee277b11ddfb578")
USDC = to_checksum_address("0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48")
POOL = to_checksum_address("0xc026395860Db2d07ee33e05fE50ed7bD583189C7")
FUSES = LaneFuses(
    supply=to_checksum_address("0x1111111111111111111111111111111111111111"),
    command=to_checksum_address("0x2222222222222222222222222222222222222222"),
    claim=to_checksum_address("0x3333333333333333333333333333333333333333"),
)
SPOKE = ChainId(8453)
ROUTE = CcipRouteConfig(
    chain_selector=15971525489660198786,
    peer=EXECUTOR,
    fee_token=ZERO_ADDRESS,
    message_gas_limit=1_200_000,
    token_gas_limit=1_000_000,
    max_fee=10**16,
    enabled=True,
)
HASH = b"\x0f" * 32
DECIMAL_CONVERSION_RATE = 10**12
OBSERVATION = BalanceObservation(
    SPOKE, 999_700, 6, 51_723_200, 1_790_235_747, 1_790_237_651, HASH
)


def _chain_ctx(chain_id: int) -> MagicMock:
    ctx = MagicMock()
    ctx.chain_id = ChainId(chain_id)
    return ctx


def _stargate_lane(hub_ctx=None, spoke_ctx=None) -> StargateLane:
    return StargateLane(
        hub_ctx=hub_ctx or _chain_ctx(1),
        spoke_ctx=spoke_ctx or _chain_ctx(SPOKE),
        executor=StargateCrosschainExecutor(EXECUTOR),
        dispatcher=StargateCrosschainDispatcher(EXECUTOR),
        fuses=FUSES,
    )


def _ccip_lane(hub_ctx=None, spoke_ctx=None, rate: int = 1) -> CcipLane:
    return CcipLane(
        hub_ctx=hub_ctx or _chain_ctx(1),
        spoke_ctx=spoke_ctx or _chain_ctx(SPOKE),
        executor=CcipCrosschainExecutor(EXECUTOR),
        dispatcher=CcipCrosschainDispatcher(EXECUTOR),
        fuses=FUSES,
        route=ROUTE,
        decimal_conversion_rate=rate,
    )


def test_lane_rejects_a_dispatcher_at_another_address():
    with pytest.raises(ValueError, match="must share one address"):
        StargateLane(
            hub_ctx=_chain_ctx(1),
            spoke_ctx=_chain_ctx(SPOKE),
            executor=StargateCrosschainExecutor(EXECUTOR),
            dispatcher=StargateCrosschainDispatcher(REMOTE_VAULT),
            fuses=FUSES,
        )


class TestActions:
    def test_stargate_actions_match_the_fuses(self):
        lane = _stargate_lane()
        assert lane.enforces_min_received is True
        supply = StargateCrosschainSupplyFuse(FUSES.supply)
        assert lane.supply(
            asset=USDC, amount=1_000_000, min_received=990_000
        ) == supply.enter(
            executor=EXECUTOR,
            asset=USDC,
            dst_chain_id=SPOKE,
            amount=1_000_000,
            send=StargateSendParams(
                options=StargateLane.DEFAULT_SUPPLY_OPTIONS, min_amount_ld=990_000
            ),
        )
        custom = StargateSendParams(
            options=OptionsBuilder.new_options().add_executor_lz_receive_option(1),
            native_drop=10**15,
        )
        assert lane.recall(amount=5, min_return=4, send=custom) == supply.exit(
            executor=EXECUTOR, dst_chain_id=SPOKE, amount=5, min_return=4, send=custom
        )
        assert lane.recall(amount=5, min_return=4) == supply.exit(
            executor=EXECUTOR,
            dst_chain_id=SPOKE,
            amount=5,
            min_return=4,
            send=StargateSendParams(options=StargateLane.DEFAULT_RECALL_OPTIONS),
        )
        cmd = Command.deposit(REMOTE_VAULT, 7)
        assert lane.send_command(cmd) == StargateCrosschainCommandFuse(
            FUSES.command
        ).send_command(executor=EXECUTOR, chain_id=SPOKE, command=cmd)
        assert lane.claim(9) == CrosschainClaimFuse(FUSES.claim).enter(
            executor=EXECUTOR, amount=9
        )
        assert lane.executor_address == EXECUTOR
        assert lane.transport_kind == CrosschainTransportKind.STARGATE_LAYERZERO
        with pytest.raises(TypeError, match="StargateLane takes StargateSendParams"):
            lane.supply(
                asset=USDC,
                amount=1,
                min_received=1,
                send=CcipSendParams(max_fee=1, gas_limit=1),
            )

    def test_ccip_actions_match_the_fuses(self):
        lane = _ccip_lane()
        assert lane.enforces_min_received is False
        supply = CcipCrosschainSupplyFuse(FUSES.supply)
        token_send = CcipSendParams(max_fee=10**16, gas_limit=1_000_000)
        message_send = CcipSendParams(max_fee=10**16, gas_limit=1_200_000)
        assert lane.supply(asset=USDC, amount=100_000, min_received=0) == supply.enter(
            executor=EXECUTOR,
            asset=USDC,
            dst_chain_id=SPOKE,
            amount=100_000,
            send=token_send,
        )
        assert lane.recall(amount=5, min_return=4) == supply.exit(
            executor=EXECUTOR,
            dst_chain_id=SPOKE,
            amount=5,
            min_return=4,
            send=message_send,
        )
        cmd = Command.redeem(REMOTE_VAULT, 3)
        assert lane.send_command(cmd) == CcipCrosschainCommandFuse(
            FUSES.command
        ).send_command(
            executor=EXECUTOR, chain_id=SPOKE, command=cmd, send=message_send
        )
        assert lane.default_command_send() == message_send
        with pytest.raises(ValueError, match="CCIP cannot enforce min_received"):
            lane.supply(asset=USDC, amount=1, min_received=1)
        with pytest.raises(ValueError, match="CCIP cannot enforce min_received"):
            lane.supply(asset=USDC, amount=1, min_received=2)
        with pytest.raises(TypeError, match="CcipLane takes CcipSendParams"):
            lane.supply(
                asset=USDC,
                amount=1,
                min_received=1,
                send=StargateSendParams(options=b""),
            )


class TestReads:
    @pytest.mark.parametrize("pending", (0, 1))
    def test_stargate_transfer_in_flight(self, pending):
        ctx = _ctx_answering(
            {selector("pendingTransferCount(uint256)"): encode(["uint8"], [pending])}
        )
        assert _stargate_lane(hub_ctx=ctx).transfer_in_flight() is bool(pending)

    @pytest.mark.parametrize(
        ("pending", "active_return", "cancelled", "expected"),
        [
            (0, bytes(32), 0, False),
            (0, HASH, 0, True),
            (1, bytes(32), 0, True),
            (0, bytes(32), 1, True),
        ],
    )
    def test_ccip_transfer_in_flight_includes_recalls(
        self, pending, active_return, cancelled, expected
    ):
        ctx = _ctx_answering(
            {
                selector("pendingTransferCount(uint256)"): encode(["uint8"], [pending]),
                selector("activeReturn(uint256)"): encode(["bytes32"], [active_return]),
                selector("cancelledRecallCount(uint256)"): encode(
                    ["uint32"], [cancelled]
                ),
            }
        )
        assert _ccip_lane(hub_ctx=ctx).transfer_in_flight() is expected

    @pytest.mark.parametrize("data", (None, "0x"))
    def test_ccip_recall_counter_absent_on_an_older_executor(self, data):
        ctx = _ctx_without_recall_counter(
            ContractRevertError("execution reverted", data)
        )
        assert _ccip_lane(hub_ctx=ctx).transfer_in_flight() is False

    @pytest.mark.parametrize(
        "error",
        [
            RpcResponseError("rate limited", -32005),
            requests.Timeout("timed out"),
            ContractRevertError("execution reverted", "0x08c379a0"),
            ContractRevertError("execution reverted", "0x12"),
        ],
        ids=["node-error", "timeout", "revert-with-data", "short-revert-data"],
    )
    def test_ccip_recall_counter_failure_reaches_the_caller(self, error):
        ctx = _ctx_without_recall_counter(error)
        with pytest.raises(type(error)):
            _ccip_lane(hub_ctx=ctx).transfer_in_flight()

    def test_ccip_recall_counter_that_does_not_decode_raises(self):
        ctx = _ctx_answering(
            {
                selector("pendingTransferCount(uint256)"): encode(["uint8"], [0]),
                selector("activeReturn(uint256)"): encode(["bytes32"], [bytes(32)]),
                selector("cancelledRecallCount(uint256)"): b"",
            }
        )
        with pytest.raises(EmptyCallResultError):
            _ccip_lane(hub_ctx=ctx).transfer_in_flight()

    def test_executor_reads_target_the_spoke(self):
        lane = _stargate_lane()
        for call, sig in (
            (lane.settled_remote_balance(), "settledRemoteBalance(uint256)"),
            (lane.outbound_in_flight(), "outboundInFlight(uint256)"),
            (lane.is_dispatcher_ready(), "isDispatcherReady(uint256)"),
            (lane.chain_blocked(), "chainBlocked(uint256)"),
            (lane.remote_state_version(), "acknowledgedRemoteStateVersion(uint256)"),
            (lane.pending_transfer_count(), "pendingTransferCount(uint256)"),
        ):
            assert call.data == selector(sig) + encode(["uint256"], [SPOKE])
        assert lane.idle_ledger().data == selector("idleLedger()")
        assert lane.get_balance().data == selector("getBalance()")
        ccip = _ccip_lane()
        assert ccip.remote_state_version().data == selector(
            "lastRemoteStateVersion(uint256)"
        ) + encode(["uint256"], [SPOKE])

    def test_has_active_command_is_normalized(self):
        ctx = MagicMock()
        ctx.call.return_value = encode(
            ["bool", "bool", "bool", "uint8", "bytes32", "uint64", "uint64"],
            [True, False, False, 1, HASH, 4, 0],
        )
        assert _stargate_lane(hub_ctx=ctx).has_active_command().call(ctx) is True
        ctx.call.return_value = encode(["bytes32"], [bytes(32)])
        assert _ccip_lane(hub_ctx=ctx).has_active_command().call(ctx) is False
        ctx.call.return_value = encode(["bytes32"], [HASH])
        assert _ccip_lane(hub_ctx=ctx).has_active_command().call(ctx) is True

    @pytest.mark.parametrize(
        ("active", "awaiting_cancel", "status", "expected"),
        [
            (True, False, CommandStatus.PENDING, True),
            (True, False, CommandStatus.FAILED, False),
            (True, True, CommandStatus.FAILED, True),
            (False, False, CommandStatus.PENDING, False),
        ],
    )
    def test_stargate_command_in_flight_tracks_receipts(
        self, active, awaiting_cancel, status, expected
    ):
        ctx = _ctx_answering(
            {
                selector("activeCommand(uint256)"): encode(
                    ["bool", "bool", "bool", "uint8", "bytes32", "uint64", "uint64"],
                    [active, False, awaiting_cancel, status, HASH, 4, 0],
                )
            }
        )
        assert _stargate_lane(hub_ctx=ctx).command_in_flight() is expected

    @pytest.mark.parametrize(
        ("command_id", "status", "expected"),
        [
            (bytes(32), None, False),
            (HASH, CommandStatus.PENDING, True),
            (HASH, CommandStatus.FAILED, False),
        ],
    )
    def test_ccip_command_in_flight_tracks_receipts(self, command_id, status, expected):
        answers = {
            selector("activeCommand(uint256)"): encode(["bytes32"], [command_id])
        }
        if status is not None:
            answers[selector("commandStatus(bytes32)")] = encode(["uint8"], [status])
        assert (
            _ccip_lane(hub_ctx=_ctx_answering(answers)).command_in_flight() is expected
        )

    def test_observation_is_normalized(self):
        ctx = MagicMock()
        ctx.call.return_value = encode(
            ["(uint256,address[],uint256[],uint64,uint64,bytes32,bool[],uint256)"],
            [(100, [REMOTE_VAULT.lower()], [900], 5, 1, HASH, [True], 0)],
        )
        assert _stargate_lane(spoke_ctx=ctx).observation().call(ctx) == LaneObservation(
            100, 1000, 5, 1, HASH
        )
        ctx.call.return_value = encode(
            ["(uint256,uint256,uint256,uint64,uint64,bytes32,uint256,uint256)"],
            [(1000, 100, 0, 4, 1, HASH, 0, 0)],
        )
        lane = _ccip_lane(spoke_ctx=ctx, rate=10**12)
        observation = lane.observation().call(ctx)
        assert observation == LaneObservation(100 * 10**12, 1000 * 10**12, 4, 1, HASH)
        assert (
            lane.attestation(
                observation,
                remote_block=51_723_200,
                remote_timestamp=1_790_235_747,
                expiry=1_790_237_651,
                receipt_at=1_790_235_700,
            ).settled_balance
            == 1000 * 10**12
        )

    def test_an_observation_not_after_the_last_receipt_is_refused(self):
        lane = _ccip_lane()
        observation = LaneObservation(1, 999_700, 6, 2, HASH)
        with pytest.raises(ValueError, match="does not follow"):
            lane.attestation(
                observation,
                remote_block=1,
                remote_timestamp=1_790_235_747,
                expiry=1_790_237_651,
                receipt_at=1_790_235_747,
            )
        assert _sel(lane.last_value_moving_receipt_at()) == selector(
            "lastValueMovingReceiptAt(uint256)"
        )
        assert _stargate_lane().last_value_moving_receipt_at() is None

    def test_an_unpriced_vault_blocks_the_attestation(self):
        ctx = MagicMock()
        ctx.call.return_value = encode(
            ["(uint256,uint256,uint256,uint64,uint64,bytes32,uint256,uint256)"],
            [(1000, 100, 0, 4, 1, HASH, 1, 0b01)],
        )
        lane = _ccip_lane(spoke_ctx=ctx, rate=10**12)
        observation = lane.observation().call(ctx)
        assert observation.unpriced_count == 1
        with pytest.raises(ValueError, match="unpriced"):
            lane.attestation(
                observation,
                remote_block=51_723_200,
                remote_timestamp=1_790_235_747,
                expiry=1_790_237_651,
                receipt_at=0,
            )


class TestAttestation:
    def test_propose_encodes_per_transport(self):
        call = _stargate_lane().propose_balance(OBSERVATION)
        assert call.data[:4] == selector(
            "proposeBalance((uint256,uint256,uint64,uint64,uint64,uint64,bytes32))"
        )
        assert call.output_types is None
        call = _ccip_lane().propose_balance(OBSERVATION)
        assert call.data[:4] == selector(
            "proposeBalance(uint256,uint256,uint64,uint64,uint64,uint64,bytes32)"
        )
        assert call.output_types == ("uint256",)
        assert decode(["uint256"] * 2, call.data[4:68]) == (SPOKE, 999_700)
        assert _ccip_lane().approve_balance(3).data == selector(
            "approveBalance(uint256)"
        ) + encode(["uint256"], [3])
        with pytest.raises(ValueError, match="this lane serves 8453"):
            _ccip_lane().propose_balance(
                BalanceObservation(ChainId(1), 1, 1, 1, 1, 1, HASH)
            )

    @pytest.mark.parametrize("make", [_stargate_lane, _ccip_lane])
    def test_proposal_id_from_logs(self, make):
        lane = make()
        proposed = {
            "address": EXECUTOR.lower(),
            "topics": ["0x" + lane.BALANCE_PROPOSED_TOPIC.hex()],
            "data": "0x"
            + encode(["uint256", "uint256", "uint256"], [42, SPOKE, 999_700]).hex(),
        }
        other_contract = dict(proposed, address=REMOTE_VAULT.lower())
        other_event = dict(proposed, topics=["0x" + (b"\x01" * 32).hex()])
        assert lane.proposal_id_from_logs([other_contract, other_event, proposed]) == 42
        assert lane.proposal_id_from_receipt({"logs": [proposed]}) == 42
        with pytest.raises(ValueError, match="no BalanceProposed log"):
            lane.proposal_id_from_logs([other_contract])


def _ctx_answering(answers: dict[bytes, bytes], chain_id: int = 1) -> MagicMock:
    """A ctx whose eth_call answers by selector and reverts on anything else."""
    ctx = MagicMock()
    ctx.chain_id = chain_id
    ctx.default_block = "latest"

    def call(to, data, block=None):
        if data[:4] in answers:
            return answers[data[:4]]
        raise ContractRevertError("execution reverted")

    ctx.call.side_effect = call
    return ctx


def _ctx_without_recall_counter(error: Exception) -> MagicMock:
    """An idle CCIP executor whose ``cancelledRecallCount`` call raises ``error``."""
    ctx = _ctx_answering(
        {
            selector("pendingTransferCount(uint256)"): encode(["uint8"], [0]),
            selector("activeReturn(uint256)"): encode(["bytes32"], [bytes(32)]),
        }
    )
    answer = ctx.call.side_effect
    counter = selector("cancelledRecallCount(uint256)")

    def call(to, data, block=None):
        if data[:4] == counter:
            raise error
        return answer(to, data, block)

    ctx.call.side_effect = call
    return ctx


class TestDiscovery:
    def test_detect_transport(self):
        ccip = _ctx_answering({selector("transportKind()"): encode(["uint8"], [2])})
        assert (
            detect_transport(ccip, EXECUTOR) == CrosschainTransportKind.CHAINLINK_CCIP
        )
        stargate = _ctx_answering(
            {selector("STARGATE_POOL()"): encode(["address"], [POOL])}
        )
        assert (
            detect_transport(stargate, EXECUTOR)
            == CrosschainTransportKind.STARGATE_LAYERZERO
        )
        zero_pool = _ctx_answering(
            {selector("STARGATE_POOL()"): encode(["address"], [ZERO_ADDRESS])}
        )
        with pytest.raises(CrosschainDiscoveryError, match="not a crosschain executor"):
            detect_transport(zero_pool, EXECUTOR)
        with pytest.raises(CrosschainDiscoveryError, match="not a crosschain executor"):
            detect_transport(_ctx_answering({}), EXECUTOR)

    @pytest.mark.parametrize(
        ("kind", "message"),
        [(0, "UNDEFINED, which has no lane"), (7, "7, which has no lane")],
    )
    def test_detect_transport_rejects_a_kind_without_a_lane(self, kind, message):
        ctx = _ctx_answering({selector("transportKind()"): encode(["uint8"], [kind])})
        with pytest.raises(CrosschainDiscoveryError, match=message):
            detect_transport(ctx, EXECUTOR)

    def test_discovery_error_is_not_a_bad_argument(self):
        assert issubclass(CrosschainDiscoveryError, IporFusionError)
        assert not issubclass(CrosschainDiscoveryError, ValueError)

    def test_discover_lane_fuses_by_market_and_selector(self):
        market = 54
        codes = {
            FUSES.supply: selector(StargateCrosschainSupplyFuse._ENTER) + b"\x00",
            FUSES.command: selector(StargateCrosschainCommandFuse._ENTER),
            FUSES.claim: selector("enter((address,uint256))"),
            # an ERC-4626 supply fuse shares the claim selector but not the market
            REMOTE_VAULT: selector("enter((address,uint256))"),
        }
        markets = {addr: market for addr in astuple(FUSES)} | {REMOTE_VAULT: 100_001}
        ctx = MagicMock()
        ctx.default_block = "latest"
        ctx.call.side_effect = lambda to, data, block=None: encode(
            ["uint256"], [markets[to]]
        )
        ctx.rpc.get_code.side_effect = lambda addr, block=None: codes[addr]
        found = discover_lane_fuses(
            ctx,
            [REMOTE_VAULT, *codes][:4],
            CrosschainTransportKind.STARGATE_LAYERZERO,
            market,
        )
        assert found == FUSES
        with pytest.raises(
            CrosschainDiscoveryError, match="no supply, command, claim fuse"
        ):
            discover_lane_fuses(
                ctx, [REMOTE_VAULT], CrosschainTransportKind.STARGATE_LAYERZERO, market
            )
        codes[REMOTE_VAULT] = selector("enter((address,uint256))")
        markets[REMOTE_VAULT] = market
        with pytest.raises(
            CrosschainDiscoveryError, match="ambiguous claim fuse"
        ) as exc_info:
            discover_lane_fuses(
                ctx, list(codes), CrosschainTransportKind.STARGATE_LAYERZERO, market
            )
        assert FUSES.claim in str(exc_info.value)
        assert REMOTE_VAULT in str(exc_info.value)
        with pytest.raises(ValueError, match="unsupported transport"):
            discover_lane_fuses(ctx, [], CrosschainTransportKind.UNDEFINED, market)

    def test_open_lane_builds_each_transport(self):
        spoke_ctx = MagicMock()
        spoke_ctx.chain_id = SPOKE
        route_raw = encode(
            ["(uint64,address,address,uint96,uint96,uint256,bool)"], [ROUTE.as_tuple()]
        )
        ccip_ctx = _ctx_answering(
            {
                selector("transportKind()"): encode(["uint8"], [2]),
                selector("ccipRoute(uint256)"): route_raw,
                selector("DECIMAL_CONVERSION_RATE()"): encode(
                    ["uint256"], [DECIMAL_CONVERSION_RATE]
                ),
            }
        )
        lane = open_lane(
            ccip_ctx, spoke_ctx, executor=EXECUTOR, market_id=54, fuses=FUSES
        )
        assert isinstance(lane, CcipLane)
        assert lane.route == ROUTE
        assert lane.decimal_conversion_rate == DECIMAL_CONVERSION_RATE
        assert lane.spoke_chain_id == SPOKE
        stargate_ctx = _ctx_answering(
            {
                selector("STARGATE_POOL()"): encode(["address"], [POOL]),
                selector("MANAGER()"): encode(["address"], [VAULT]),
                selector("getFuses()"): encode(
                    ["address[]"], [[FUSES.supply, FUSES.command, FUSES.claim]]
                ),
                selector("MARKET_ID()"): encode(["uint256"], [54]),
            }
        )
        codes = {
            FUSES.supply: selector(StargateCrosschainSupplyFuse._ENTER),
            FUSES.command: selector(StargateCrosschainCommandFuse._ENTER),
            FUSES.claim: selector("enter((address,uint256))"),
        }
        stargate_ctx.rpc.get_code.side_effect = lambda addr, block=None: codes[addr]
        lane = open_lane(stargate_ctx, spoke_ctx, executor=EXECUTOR, market_id=54)
        assert isinstance(lane, StargateLane)
        assert lane.fuses == FUSES
        assert isinstance(lane, CrosschainLane)


CCIP_EXECUTOR = to_checksum_address("0xb99ab307ce3df269b9f8763657fa128bbd38e2aa")
CCIP_FUSES = LaneFuses(
    supply=to_checksum_address("0x4444444444444444444444444444444444444444"),
    command=to_checksum_address("0x5555555555555555555555555555555555555555"),
    claim=FUSES.claim,
)
STARGATE_FACTORY = to_checksum_address("0xb7894a9081d9060ced0b2e33714cdb075de67b9e")
CCIP_FACTORY = to_checksum_address("0xf360e8b00694c03fdc33dc2c54396fa41fabaadf")
PROPOSER = to_checksum_address("0x4F56543f62aB0186bA390e754EFC6c0870Dc5df5")
APPROVER = to_checksum_address("0xCeE5C4272E246A424AeDE992c987966736E0F63b")
ARBITRUM = ChainId(42161)
ARBITRUM_VAULT = to_checksum_address("0x174bfA12935AC416caA7d27397Bd4f3b15175980")
MARKET = 54


def _sel(call) -> bytes:
    return bytes(call.data[:4])


class TestLaneParts:
    @pytest.mark.parametrize(
        ("active_return", "cancelled"), [(bytes(32), 0), (HASH, 0), (bytes(32), 2)]
    )
    def test_ccip_attestation_waits_for_an_unresolved_recall(
        self, active_return, cancelled
    ):
        ctx = _ctx_answering(
            {
                selector("settledRemoteBalance(uint256)"): encode(["uint256"], [5]),
                selector("pendingTransferCount(uint256)"): encode(["uint8"], [0]),
                selector("activeReturn(uint256)"): encode(["bytes32"], [active_return]),
                selector("activeCommand(uint256)"): encode(["bytes32"], [bytes(32)]),
                selector("lastApprovedObservedAt(uint256)"): encode(["uint64"], [0]),
                selector("cancelledRecallCount(uint256)"): encode(
                    ["uint32"], [cancelled]
                ),
            }
        )
        assert _ccip_lane(hub_ctx=ctx).needs_attestation(now=9999) is (
            active_return == bytes(32) and not cancelled
        )

    def test_fuse_encoders_come_from_the_lane_class(self):
        lane = _stargate_lane()
        assert StargateLane.supply_fuse_cls is StargateCrosschainSupplyFuse
        assert isinstance(lane.supply_fuse, StargateCrosschainSupplyFuse)
        assert isinstance(lane.command_fuse, StargateCrosschainCommandFuse)
        assert isinstance(lane.claim_fuse, CrosschainClaimFuse)
        ccip = _ccip_lane()
        assert isinstance(ccip.supply_fuse, CcipCrosschainSupplyFuse)
        assert isinstance(ccip.command_fuse, CcipCrosschainCommandFuse)
        assert LANES == {
            CrosschainTransportKind.STARGATE_LAYERZERO: StargateLane,
            CrosschainTransportKind.CHAINLINK_CCIP: CcipLane,
        }

    @pytest.mark.parametrize("make", [_stargate_lane, _ccip_lane])
    def test_attestation_marks_the_accounted_balance(self, make):
        lane = make()
        observation = LaneObservation(
            tracked_idle=1,
            accounted_balance=999_700,
            state_version=6,
            command_config_epoch=2,
            tracked_position_set_hash=HASH,
        )
        assert lane.attestation(
            observation,
            remote_block=51_723_200,
            remote_timestamp=1_790_235_747,
            expiry=1_790_237_651,
            receipt_at=0,
        ) == BalanceObservation(
            SPOKE, 999_700, 6, 51_723_200, 1_790_235_747, 1_790_237_651, HASH
        )

    def test_staleness_max_per_transport(self):
        stargate = _stargate_lane()
        assert _sel(stargate.staleness_max()) == selector("STALENESS_MAX()")
        ccip = _ccip_lane()
        assert _sel(ccip.staleness_max()) == selector("BALANCE_STALENESS_MAX()")

    @pytest.mark.parametrize(
        (
            "settled",
            "pending",
            "command_active",
            "awaiting_cancel",
            "command_status",
            "last",
            "now",
            "margin",
            "due",
        ),
        [
            (5, 0, False, False, CommandStatus.NONE, 1_000, 4_601, 0, True),
            (5, 0, False, False, CommandStatus.NONE, 1_000, 4_600, 0, False),
            (5, 0, False, False, CommandStatus.NONE, 1_000, 4_560, 60, True),
            (5, 0, False, False, CommandStatus.NONE, 0, 10, 0, True),
            (0, 0, False, False, CommandStatus.NONE, 0, 10, 0, False),
            (5, 1, False, False, CommandStatus.NONE, 1_000, 9_999, 0, False),
            (5, 0, True, False, CommandStatus.PENDING, 0, 10, 0, False),
            (5, 0, True, False, CommandStatus.FAILED, 0, 10, 0, True),
            (5, 0, True, True, CommandStatus.FAILED, 0, 10, 0, False),
        ],
    )
    def test_needs_attestation(
        self,
        settled,
        pending,
        command_active,
        awaiting_cancel,
        command_status,
        last,
        now,
        margin,
        due,
    ):
        probe = _stargate_lane()
        answers = {
            _sel(probe.settled_remote_balance()): encode(["uint256"], [settled]),
            _sel(probe.pending_transfer_count()): encode(["uint256"], [pending]),
            selector("activeCommand(uint256)"): encode(
                ["bool", "bool", "bool", "uint8", "bytes32", "uint64", "uint64"],
                [
                    command_active,
                    False,
                    awaiting_cancel,
                    command_status,
                    HASH,
                    4,
                    0,
                ],
            ),
            _sel(probe.last_approved_observed_at()): encode(["uint64"], [last]),
            _sel(probe.staleness_max()): encode(["uint256"], [3_600]),
        }
        lane = _stargate_lane(hub_ctx=_ctx_answering(answers))
        assert lane.needs_attestation(now=now, margin=margin) is due


def _deployment_ctx() -> MagicMock:
    """A hub whose crosschain market grants two executors (one per transport)
    and two remote vaults; the CCIP executor serves Base only."""
    substrates = [
        CrosschainSubstrateLib.executor_substrate(EXECUTOR),
        CrosschainSubstrateLib.executor_substrate(CCIP_EXECUTOR),
        CrosschainSubstrateLib.remote_vault_substrate(SPOKE, REMOTE_VAULT),
        CrosschainSubstrateLib.remote_vault_substrate(ARBITRUM, ARBITRUM_VAULT),
    ]
    fuses = [
        FUSES.supply,
        FUSES.command,
        CCIP_FUSES.supply,
        CCIP_FUSES.command,
        FUSES.claim,
    ]
    probe_vault = PlasmaVault(VAULT)
    probe_exec = StargateCrosschainExecutor(EXECUTOR)
    route_raw = encode(
        ["(uint64,address,address,uint96,uint96,uint256,bool)"],
        [replace(ROUTE, peer=CCIP_EXECUTOR).as_tuple()],
    )
    by_selector: dict[tuple[str, bytes], bytes] = {
        (VAULT, _sel(probe_vault.get_market_substrates(MARKET))): encode(
            ["bytes32[]"], [substrates]
        ),
        (VAULT, _sel(probe_vault.get_fuses())): encode(["address[]"], [fuses]),
        (EXECUTOR, selector("STARGATE_POOL()")): encode(["address"], [POOL]),
        (EXECUTOR, _sel(probe_exec.manager())): encode(["address"], [VAULT]),
        (EXECUTOR, _sel(probe_exec.asset())): encode(["address"], [USDC]),
        (CCIP_EXECUTOR, _sel(probe_exec.asset())): encode(["address"], [USDC]),
        (EXECUTOR, _sel(probe_exec.factory())): encode(["address"], [STARGATE_FACTORY]),
        (EXECUTOR, _sel(probe_exec.balance_proposer())): encode(
            ["address"], [PROPOSER]
        ),
        (EXECUTOR, _sel(probe_exec.balance_approver())): encode(
            ["address"], [APPROVER]
        ),
        (CCIP_EXECUTOR, selector("transportKind()")): encode(["uint8"], [2]),
        (CCIP_EXECUTOR, _sel(probe_exec.manager())): encode(["address"], [VAULT]),
        (CCIP_EXECUTOR, _sel(probe_exec.factory())): encode(
            ["address"], [CCIP_FACTORY]
        ),
        (CCIP_EXECUTOR, _sel(probe_exec.balance_proposer())): encode(
            ["address"], [PROPOSER]
        ),
        (CCIP_EXECUTOR, _sel(probe_exec.balance_approver())): encode(
            ["address"], [APPROVER]
        ),
        (CCIP_EXECUTOR, selector("ccipRoute(uint256)")): route_raw,
        (CCIP_EXECUTOR, selector("DECIMAL_CONVERSION_RATE()")): encode(
            ["uint256"], [DECIMAL_CONVERSION_RATE]
        ),
    }
    by_selector |= {
        (fuse, selector("MARKET_ID()")): encode(["uint256"], [MARKET]) for fuse in fuses
    }
    by_data: dict[tuple[str, bytes], bytes] = {
        (EXECUTOR, bytes(probe_exec.has_dispatcher(SPOKE).data)): encode(
            ["bool"], [True]
        ),
        (EXECUTOR, bytes(probe_exec.has_dispatcher(ARBITRUM).data)): encode(
            ["bool"], [True]
        ),
        (CCIP_EXECUTOR, bytes(probe_exec.has_dispatcher(SPOKE).data)): encode(
            ["bool"], [True]
        ),
        (CCIP_EXECUTOR, bytes(probe_exec.has_dispatcher(ARBITRUM).data)): encode(
            ["bool"], [False]
        ),
    }
    codes = {
        FUSES.supply: selector(StargateCrosschainSupplyFuse._ENTER),
        FUSES.command: selector(StargateCrosschainCommandFuse._ENTER),
        CCIP_FUSES.supply: selector(CcipCrosschainSupplyFuse._ENTER),
        CCIP_FUSES.command: selector(CcipCrosschainCommandFuse._ENTER),
        FUSES.claim: selector("enter((address,uint256))"),
    }
    ctx = MagicMock()
    ctx.chain_id = 1
    ctx.default_block = "latest"

    def call(to, data, block=None):
        data = bytes(data)
        if (to, data) in by_data:
            return by_data[(to, data)]
        if (to, data[:4]) in by_selector:
            return by_selector[(to, data[:4])]
        raise ContractRevertError("execution reverted")

    ctx.call.side_effect = call
    ctx.rpc.get_code.side_effect = lambda addr, block=None: codes[addr]
    return ctx


class TestDeploymentDiscovery:
    def test_discover_deployment_reads_the_market_grants(self):
        deployment = discover_deployment(_deployment_ctx(), VAULT, MARKET)
        assert deployment.vault == VAULT
        assert deployment.spoke_chain_ids == (SPOKE, ARBITRUM)
        assert deployment.remote_vaults == {
            SPOKE: (REMOTE_VAULT,),
            ARBITRUM: (ARBITRUM_VAULT,),
        }
        stargate = deployment.executor(CrosschainTransportKind.STARGATE_LAYERZERO)
        assert stargate == CrosschainExecutorInfo(
            address=EXECUTOR,
            transport_kind=CrosschainTransportKind.STARGATE_LAYERZERO,
            factory=STARGATE_FACTORY,
            fuses=FUSES,
            balance_proposer=PROPOSER,
            balance_approver=APPROVER,
            spoke_chain_ids=(SPOKE, ARBITRUM),
            vault=VAULT,
            market_id=MARKET,
            manager=VAULT,
            asset=USDC,
            fuse_candidates=LaneFuseCandidates(
                (FUSES.supply,), (FUSES.command,), (FUSES.claim,)
            ),
            unread=(),
        )
        assert stargate.problems == ()
        ccip = deployment.executor(CrosschainTransportKind.CHAINLINK_CCIP)
        assert ccip.fuses == CCIP_FUSES
        assert ccip.factory == CCIP_FACTORY
        assert ccip.spoke_chain_ids == (SPOKE,)
        with pytest.raises(CrosschainDiscoveryError, match="0 UNDEFINED executors"):
            deployment.executor(CrosschainTransportKind.UNDEFINED)

    def test_discover_deployment_reports_a_foreign_executor(self):
        ctx = _deployment_ctx()
        inner = ctx.call.side_effect
        manager = _sel(StargateCrosschainExecutor(EXECUTOR).manager())

        def call(to, data, block=None):
            if to == CCIP_EXECUTOR and bytes(data)[:4] == manager:
                return encode(["address"], [REMOTE_VAULT])
            return inner(to, data, block)

        ctx.call.side_effect = call
        foreign = discover_deployment(ctx, VAULT, MARKET).executors[1]
        assert (foreign.address, foreign.manager) == (CCIP_EXECUTOR, REMOTE_VAULT)
        assert foreign.fuses is None

    @pytest.mark.parametrize(
        ("substrate", "message"),
        [
            (
                CrosschainSubstrate(CrosschainSubstrateType.EXECUTOR, SPOKE, EXECUTOR),
                "executor substrate .* has nonzero chain id 8453",
            ),
            (
                CrosschainSubstrate(
                    CrosschainSubstrateType.REMOTE_VAULT, ChainId(0), REMOTE_VAULT
                ),
                "remote vault substrate .* has zero chain id",
            ),
        ],
    )
    def test_discover_deployment_rejects_noncanonical_substrates(
        self, substrate, message
    ):
        ctx = _deployment_ctx()
        malformed = CrosschainSubstrateLib.substrate_to_bytes32(substrate)
        market_substrates_selector = selector("getMarketSubstrates(uint256)")

        def call(to, data, block=None):
            if to == VAULT and bytes(data)[:4] == market_substrates_selector:
                return encode(["bytes32[]"], [[malformed]])
            raise AssertionError("unexpected executor probe")

        ctx.call.side_effect = call
        with pytest.raises(CrosschainDiscoveryError, match=message):
            discover_deployment(ctx, VAULT, MARKET)
        assert ctx.call.call_count == 1

    def test_discover_deployment_rejects_an_unknown_substrate_type(self):
        ctx = _deployment_ctx()
        unknown = bytes([0xFF]) + bytes(11) + bytes.fromhex(EXECUTOR[2:])
        market_substrates_selector = selector("getMarketSubstrates(uint256)")

        def call(to, data, block=None):
            if to == VAULT and bytes(data)[:4] == market_substrates_selector:
                return encode(["bytes32[]"], [[unknown]])
            raise AssertionError("unexpected executor probe")

        ctx.call.side_effect = call
        with pytest.raises(CrosschainDiscoveryError, match="does not decode"):
            discover_deployment(ctx, VAULT, MARKET)

    def test_open_lanes_one_per_executor_and_served_spoke(self):
        hub_ctx = _deployment_ctx()
        deployment = discover_deployment(hub_ctx, VAULT, MARKET)
        base_ctx, arbitrum_ctx = MagicMock(), MagicMock()
        base_ctx.chain_id, arbitrum_ctx.chain_id = SPOKE, ARBITRUM
        lanes = open_lanes(hub_ctx, {SPOKE: base_ctx}, deployment=deployment)
        assert [(type(lane), lane.spoke_chain_id) for lane in lanes] == [
            (StargateLane, SPOKE),
            (CcipLane, SPOKE),
        ]
        lanes = open_lanes(
            hub_ctx, {SPOKE: base_ctx, ARBITRUM: arbitrum_ctx}, deployment=deployment
        )
        assert [(type(lane), lane.spoke_chain_id) for lane in lanes] == [
            (StargateLane, SPOKE),
            (StargateLane, ARBITRUM),
            (CcipLane, SPOKE),
        ]
        assert [lane.executor_address for lane in lanes] == [
            EXECUTOR,
            EXECUTOR,
            CCIP_EXECUTOR,
        ]
        ccip = next(lane for lane in lanes if isinstance(lane, CcipLane))
        assert (
            ccip.route == replace(ROUTE, peer=CCIP_EXECUTOR)
            and ccip.fuses == CCIP_FUSES
        )
        assert ccip.decimal_conversion_rate == DECIMAL_CONVERSION_RATE


def test_id_getters_decode_into_the_types_their_writes_take():
    ccip = CcipCrosschainExecutor(EXECUTOR)
    stargate = StargateCrosschainExecutor(EXECUTOR)
    word = encode(["bytes32"], [b"\x01" * 32])
    number = encode(["uint256"], [7])
    chain = ChainId(1)
    assert ccip.active_return(chain).decode(word) == b"\x01" * 32
    assert ccip.asset_id().decode(word) == b"\x01" * 32
    assert ccip.active_proposal_id(chain).decode(number) == 7
    assert stargate.active_proposal_id(chain).decode(number) == 7
    assert stargate.pending_request_by_chain(chain).decode(number) == 7
    assert type(ccip.asset_id().decode(word)) is bytes


class TestContextOwnership:
    """The executor and its dispatcher share one address, so only the context
    tells the chains apart: the lane reads the executor on ``hub_ctx`` and
    leaves the choice for the Calls it returns to the caller."""

    @staticmethod
    def _wrong_chain(chain_id: int) -> MagicMock:
        ctx = _chain_ctx(chain_id)
        ctx.call.side_effect = AssertionError("read on the wrong chain")
        return ctx

    def test_lane_keeps_both_contexts_and_derives_the_spoke(self):
        hub, spoke = _chain_ctx(1), _chain_ctx(SPOKE)
        lane = _stargate_lane(hub_ctx=hub, spoke_ctx=spoke)
        assert lane.hub_ctx is hub
        assert lane.spoke_ctx is spoke
        assert lane.spoke_chain_id == SPOKE
        assert not hasattr(lane.observation(), "ctx")

    @pytest.mark.parametrize("factory", [_stargate_lane, _ccip_lane])
    def test_eager_predicates_read_only_the_hub(self, factory):
        probe = factory()
        active_command = (
            encode(
                ["bool", "bool", "bool", "uint8", "bytes32", "uint64", "uint64"],
                [False, False, False, 0, HASH, 0, 0],
            )
            if factory is _stargate_lane
            else encode(["bytes32"], [bytes(32)])
        )
        hub = _ctx_answering(
            {
                _sel(probe.settled_remote_balance()): encode(["uint256"], [5]),
                _sel(probe.pending_transfer_count()): encode(["uint256"], [0]),
                selector("activeReturn(uint256)"): encode(["bytes32"], [bytes(32)]),
                selector("cancelledRecallCount(uint256)"): encode(["uint32"], [0]),
                selector("activeCommand(uint256)"): active_command,
                _sel(probe.last_approved_observed_at()): encode(["uint64"], [0]),
                _sel(probe.staleness_max()): encode(["uint256"], [3_600]),
            }
        )
        spoke = self._wrong_chain(SPOKE)
        lane = factory(hub_ctx=hub, spoke_ctx=spoke)

        assert lane.transfer_in_flight() is False
        assert lane.command_in_flight() is False
        assert lane.needs_attestation(now=10) is True
        assert hub.call.called
        spoke.call.assert_not_called()

    @pytest.mark.parametrize("factory", [_stargate_lane, _ccip_lane])
    def test_read_hub_state_batches_the_executor_on_the_hub(self, factory):
        probe = factory()
        active_command = (
            encode(
                ["bool", "bool", "bool", "uint8", "bytes32", "uint64", "uint64"],
                [True, False, False, 1, HASH, 0, 0],
            )
            if factory is _stargate_lane
            else encode(["bytes32"], [HASH])
        )
        answers = {
            _sel(probe.settled_remote_balance()): encode(["uint256"], [5]),
            _sel(probe.outbound_in_flight()): encode(["uint256"], [6]),
            _sel(probe.idle_ledger()): encode(["uint256"], [7]),
            _sel(probe.is_dispatcher_ready()): encode(["bool"], [True]),
            _sel(probe.chain_blocked()): encode(["bool"], [False]),
            _sel(probe.last_approved_observed_at()): encode(["uint64"], [8]),
            _sel(probe.staleness_max()): encode(["uint256"], [3_600]),
            _sel(probe.remote_state_version()): encode(["uint64"], [9]),
            selector("activeCommand(uint256)"): active_command,
            _sel(probe.pending_transfer_count()): encode(["uint256"], [2]),
        }
        if factory is _ccip_lane:
            answers[selector("lastValueMovingReceiptAt(uint256)")] = encode(
                ["uint64"], [4]
            )
        hub = _chain_ctx(1)
        hub.default_block = 7
        hub.call.side_effect = multicall_aware(lambda _to, data: answers[data[:4]])
        spoke = self._wrong_chain(SPOKE)

        state = factory(hub_ctx=hub, spoke_ctx=spoke).read_hub_state()

        assert state == LaneHubState(
            settled_remote_balance=Amount(5),
            outbound_in_flight=Amount(6),
            idle_ledger=Amount(7),
            dispatcher_ready=True,
            chain_blocked=False,
            last_approved_observed_at=8,
            last_value_moving_receipt_at=4 if factory is _ccip_lane else 0,
            staleness_max=3_600,
            remote_state_version=9,
            has_active_command=True,
            pending_transfer_count=2,
        )
        assert hub.call.call_count == 1
        spoke.call.assert_not_called()

    @pytest.mark.parametrize(
        ("tag", "number"), [("latest", 100), ("safe", 90), ("finalized", 80)]
    )
    def test_read_hub_state_pins_an_unpinned_hub_once(self, tag, number):
        probe = _stargate_lane()
        answers = {
            _sel(probe.settled_remote_balance()): encode(["uint256"], [5]),
            _sel(probe.outbound_in_flight()): encode(["uint256"], [6]),
            _sel(probe.idle_ledger()): encode(["uint256"], [7]),
            _sel(probe.is_dispatcher_ready()): encode(["bool"], [True]),
            _sel(probe.chain_blocked()): encode(["bool"], [False]),
            _sel(probe.last_approved_observed_at()): encode(["uint64"], [8]),
            _sel(probe.staleness_max()): encode(["uint256"], [3_600]),
            _sel(probe.remote_state_version()): encode(["uint64"], [9]),
            selector("activeCommand(uint256)"): encode(
                ["bool", "bool", "bool", "uint8", "bytes32", "uint64", "uint64"],
                [False, False, False, 0, HASH, 0, 0],
            ),
            _sel(probe.pending_transfer_count()): encode(["uint256"], [0]),
        }
        pinned = _chain_ctx(1)
        # No Multicall3 on the chain: every read falls back to its own eth_call,
        # each of which must still land on the pinned copy.
        pinned.call.side_effect = lambda to, data, block=None: (
            b"" if to == MULTICALL3_ADDRESS else answers[bytes(data[:4])]
        )
        hub = self._wrong_chain(1)
        hub.default_block = tag
        hub.rpc.get_block.side_effect = lambda block: {
            "latest": {"number": 100},
            "safe": {"number": 90},
            "finalized": {"number": 80},
        }[block]
        hub.at_block.return_value = pinned

        state = _stargate_lane(hub_ctx=hub).read_hub_state()

        hub.rpc.get_block.assert_called_once_with(tag)
        hub.at_block.assert_called_once_with(number)
        hub.call.assert_not_called()
        assert pinned.call.call_count == 1 + len(answers)
        assert state.settled_remote_balance == 5
        assert state.has_active_command is False

    def test_read_observation_runs_on_the_spoke(self):
        hub = self._wrong_chain(1)
        spoke = _ctx_answering(
            {
                selector("observation()"): encode(
                    [
                        "(uint256,address[],uint256[],uint64,uint64,bytes32,bool[],uint256)"
                    ],
                    [(7, [], [], 3, 1, HASH, [], 0)],
                )
            },
            chain_id=SPOKE,
        )

        observation = _stargate_lane(hub_ctx=hub, spoke_ctx=spoke).read_observation()

        assert observation.accounted_balance == 7
        hub.call.assert_not_called()

    def test_returned_calls_run_where_the_caller_says(self):
        hub = self._wrong_chain(1)
        spoke = _ctx_answering(
            {
                selector("observation()"): encode(
                    [
                        "(uint256,address[],uint256[],uint64,uint64,bytes32,bool[],uint256)"
                    ],
                    [(7, [], [], 3, 1, HASH, [], 0)],
                )
            },
            chain_id=SPOKE,
        )
        lane = _stargate_lane(hub_ctx=hub, spoke_ctx=spoke)

        observation = lane.observation().call(lane.spoke_ctx)

        assert observation.accounted_balance == 7
        hub.call.assert_not_called()

    def _ccip_hub(self, route: CcipRouteConfig) -> MagicMock:
        return _ctx_answering(
            {
                selector("ccipRoute(uint256)"): encode(
                    ["(uint64,address,address,uint96,uint96,uint256,bool)"],
                    [route.as_tuple()],
                ),
                selector("DECIMAL_CONVERSION_RATE()"): encode(
                    ["uint256"], [DECIMAL_CONVERSION_RATE]
                ),
            }
        )

    def test_ccip_open_refuses_a_spoke_without_a_route(self):
        unregistered = CcipRouteConfig(
            chain_selector=0,
            peer=ZERO_ADDRESS,
            fee_token=ZERO_ADDRESS,
            message_gas_limit=0,
            token_gas_limit=0,
            max_fee=0,
            enabled=False,
        )
        with pytest.raises(CrosschainDiscoveryError, match="has no route to chain"):
            CcipLane.open(
                self._ccip_hub(unregistered),
                self._wrong_chain(SPOKE),
                executor=EXECUTOR,
                fuses=FUSES,
            )

    def test_ccip_open_refuses_a_route_to_another_peer(self):
        foreign = replace(ROUTE, peer=REMOTE_VAULT)
        with pytest.raises(CrosschainDiscoveryError, match="not to the dispatcher"):
            CcipLane.open(
                self._ccip_hub(foreign),
                self._wrong_chain(SPOKE),
                executor=EXECUTOR,
                fuses=FUSES,
            )

    def test_a_disabled_route_opens_but_refuses_default_send(self):
        lane = CcipLane.open(
            self._ccip_hub(replace(ROUTE, enabled=False)),
            self._wrong_chain(SPOKE),
            executor=EXECUTOR,
            fuses=FUSES,
        )
        with pytest.raises(CrosschainDiscoveryError, match="is disabled"):
            lane.default_send(token=True)

    def test_ccip_open_reads_the_route_on_the_hub(self):
        route_raw = encode(
            ["(uint64,address,address,uint96,uint96,uint256,bool)"], [ROUTE.as_tuple()]
        )
        hub = _ctx_answering(
            {
                selector("ccipRoute(uint256)"): route_raw,
                selector("DECIMAL_CONVERSION_RATE()"): encode(
                    ["uint256"], [DECIMAL_CONVERSION_RATE]
                ),
            }
        )
        spoke = self._wrong_chain(SPOKE)

        lane = CcipLane.open(hub, spoke, executor=EXECUTOR, fuses=FUSES)

        assert lane.route == ROUTE
        assert lane.decimal_conversion_rate == DECIMAL_CONVERSION_RATE
        assert lane.spoke_chain_id == SPOKE
        route_data = [
            c.args[1]
            for c in hub.call.call_args_list
            if c.args[1][:4] == selector("ccipRoute(uint256)")
        ]
        assert route_data == [
            selector("ccipRoute(uint256)") + encode(["uint256"], [SPOKE])
        ]
        spoke.call.assert_not_called()


def _node_error(error: dict) -> Exception:
    """The exception ``RpcClient`` raises for an ``eth_call`` answered ``error``."""
    with pytest.raises(RpcError) as raised:
        rpc_codec.unwrap({"jsonrpc": "2.0", "id": 1, "error": error}, 1, executes=True)
    return raised.value


def _ctx_failing(answers: dict[bytes, object], chain_id: int = 1) -> MagicMock:
    """Like ``_ctx_answering``; an answer that is an exception is raised."""
    ctx = _ctx_answering({}, chain_id)

    def call(to, data, block=None):
        answer = answers.get(data[:4], _node_error(REVERT_WITHOUT_DATA))
        if isinstance(answer, Exception):
            raise answer
        return answer

    ctx.call.side_effect = call
    return ctx


REVERT_WITHOUT_DATA = {"code": 3, "message": "execution reverted", "data": "0x"}
#: How nodes report a call to a function the contract does not answer.
ABSENT = {
    "revert without data": REVERT_WITHOUT_DATA,
    "revert with data": {
        "code": 3,
        "message": "execution reverted",
        "data": "0x08c379a0" + "00" * 64,
    },
    "revert by text": {"code": -32000, "message": "execution reverted"},
    "revert by code": {"code": 3, "message": "revert: InvalidFEOpcode"},
    "geth invalid opcode": {"code": -32000, "message": "invalid opcode: INVALID"},
    "geth bad jump": {"code": -32000, "message": "invalid jump destination"},
    "geth stack underflow": {"code": -32000, "message": "stack underflow (0 <=> 2)"},
    "anvil invalid opcode": {"code": -32003, "message": "EVM error InvalidFEOpcode"},
    "anvil unknown opcode": {"code": -32003, "message": "EVM error OpcodeNotFound"},
    "anvil bad jump": {"code": -32003, "message": "EVM error InvalidJump"},
}
#: Answers that say nothing about the contract.
NODE_FAILURES = {
    "rate limit": {"code": -32005, "message": "rate limit exceeded"},
    "internal error": {"code": -32603, "message": "internal error"},
    "out of gas": {"code": -32003, "message": "out of gas"},
}
STARGATE_ANSWER = {selector("STARGATE_POOL()"): encode(["address"], [POOL])}


class TestProbeErrors:
    @pytest.mark.parametrize("error", ABSENT.values(), ids=ABSENT)
    def test_a_function_the_contract_does_not_answer_is_absent(self, error):
        absent = {selector("transportKind()"): _node_error(error)}
        assert (
            detect_transport(_ctx_failing(absent | STARGATE_ANSWER), EXECUTOR)
            == CrosschainTransportKind.STARGATE_LAYERZERO
        )
        neither = absent | {selector("STARGATE_POOL()"): _node_error(error)}
        with pytest.raises(CrosschainDiscoveryError, match="not a crosschain executor"):
            detect_transport(_ctx_failing(neither), EXECUTOR)

    def test_an_address_without_code_is_no_executor(self):
        empty = {
            selector("transportKind()"): b"",
            selector("STARGATE_POOL()"): b"",
        }
        with pytest.raises(CrosschainDiscoveryError, match="not a crosschain executor"):
            detect_transport(_ctx_failing(empty), EXECUTOR)

    @pytest.mark.parametrize("probed", ["transportKind()", "STARGATE_POOL()"])
    @pytest.mark.parametrize("error", NODE_FAILURES.values(), ids=NODE_FAILURES)
    def test_a_node_failure_reaches_the_caller(self, probed, error):
        answers = STARGATE_ANSWER | {selector(probed): _node_error(error)}
        with pytest.raises(RpcResponseError, match=error["message"]):
            detect_transport(_ctx_failing(answers), EXECUTOR)

    @pytest.mark.parametrize("order", [(0, 1), (1, 0)])
    @pytest.mark.parametrize("limited", [0, 1])
    def test_a_rate_limit_does_not_pick_between_two_supply_fuses(self, order, limited):
        supplies = (FUSES.supply, REMOTE_VAULT)
        code = selector(StargateCrosschainSupplyFuse._ENTER)
        codes = {
            supplies[0]: code,
            supplies[1]: code,
            FUSES.command: selector(StargateCrosschainCommandFuse._ENTER),
            FUSES.claim: selector("enter((address,uint256))"),
        }
        fuses = [supplies[i] for i in order] + [FUSES.command, FUSES.claim]

        def call(to, data, block=None):
            if to == supplies[limited]:
                raise _node_error(NODE_FAILURES["rate limit"])
            return encode(["uint256"], [54])

        ctx = MagicMock()
        ctx.default_block = "latest"
        ctx.call.side_effect = call
        ctx.rpc.get_code.side_effect = lambda addr, block=None: codes[addr]
        with pytest.raises(RpcResponseError, match="rate limit"):
            discover_lane_fuses(
                ctx, fuses, CrosschainTransportKind.STARGATE_LAYERZERO, 54
            )
