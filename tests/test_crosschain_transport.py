"""Offline tests for the transport seam and the relay simulator: synthetic
``PacketSent`` / ``CCIPMessageSent`` logs in, delivery calls out, and a scripted
provider driving ``CrosschainSimulator.relay`` across two chains."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from _crosschain import (
    BASE,
    BASE_CCIP_ROUTER,
    BASE_CHAIN_SELECTOR,
    BASE_EID,
    BASE_STARGATE_USDC_POOL,
    BASE_TOKEN_MESSAGING,
    BASE_USDC,
    CCIP_ON_RAMP,
    ETHEREUM,
    ETHEREUM_CCIP_ROUTER,
    ETHEREUM_CHAIN_SELECTOR,
    ETHEREUM_EID,
    ETHEREUM_STARGATE_USDC_POOL,
    ETHEREUM_TOKEN_MESSAGING,
    ETHEREUM_USDC,
    LAYERZERO_ENDPOINT,
    STARGATE_EXECUTOR,
    ccip_transport,
    stargate_transport,
)
from _simulate import SimulateNode, ok_result
from eth_abi import decode, encode
from eth_utils import function_signature_to_4byte_selector, keccak, to_checksum_address
from hypothesis import given, settings
from hypothesis import strategies as st
from test_crosschain_encoding import (
    _packet_bytes,
    ccip_message_sent_log,
    encode_message_v1,
)

from ipor_fusion import SimulationRunError
from ipor_fusion.core.contract import Call
from ipor_fusion.crosschain import (
    SYNTHETIC_TOKEN_SOURCE,
    CcipChain,
    CcipCrosschainDispatcher,
    CcipCrosschainExecutor,
    CrosschainSimulator,
    CrosschainTransport,
    CrosschainTransportKind,
    DeliveryCall,
    OptionsBuilder,
    OutboundMessage,
    Packet,
    StargateChain,
    StargateCrosschainDispatcher,
    StargateCrosschainExecutor,
    StargateTransport,
    log_bytes,
)
from ipor_fusion.crosschain.ccip.chainlink import ccip_on_ramps
from ipor_fusion.crosschain.stargate.layerzero import (
    PACKET_SENT_TOPIC,
    address_to_bytes32,
)
from ipor_fusion.types import ZERO_ADDRESS, ChainId

TRANSFER_SELECTOR = function_signature_to_4byte_selector("transfer(address,uint256)")
GUID = b"\xab" * 32
OTHER_ON_RAMP = to_checksum_address("0x" + "66" * 20)


def packet_sent_log(endpoint: str, packet: bytes, options: bytes = b"") -> dict:
    return {
        "address": endpoint,
        "topics": ["0x" + PACKET_SENT_TOPIC.hex()],
        "data": "0x"
        + encode(["bytes", "bytes", "address"], [packet, options, ZERO_ADDRESS]).hex(),
    }


def _envelope(msg_type: int) -> bytes:
    return encode(["uint8", "uint8", "bytes"], [3, msg_type, b"\x11" * 32])


def _taxi(amount_sd: int, envelope: bytes) -> bytes:
    return (
        b"\x01"
        + (1).to_bytes(2, "big")
        + address_to_bytes32(STARGATE_EXECUTOR)
        + amount_sd.to_bytes(8, "big")
        + address_to_bytes32(STARGATE_EXECUTOR)
        + envelope
    )


class TestStargateTransport:
    @pytest.mark.parametrize("raw", [None, b"packet", (b"packet", b"taxi")])
    def test_delivery_needs_a_stargate_frame(self, raw):
        message = OutboundMessage(
            CrosschainTransportKind.STARGATE_LAYERZERO,
            GUID,
            ETHEREUM,
            BASE,
            STARGATE_EXECUTOR,
            STARGATE_EXECUTOR,
            b"",
            raw=raw,
        )
        with pytest.raises(TypeError, match="not a Stargate message"):
            stargate_transport().delivery_calls(message)

    def test_plain_message_and_delivery(self):
        transport = stargate_transport()
        message = _envelope(9)
        packet = _packet_bytes(
            nonce=4,
            src_eid=ETHEREUM_EID,
            sender=STARGATE_EXECUTOR,
            dst_eid=BASE_EID,
            receiver=STARGATE_EXECUTOR,
            guid=GUID,
            message=message,
        )
        noise = [
            {
                "address": ETHEREUM_USDC,
                "topics": ["0x" + PACKET_SENT_TOPIC.hex()],
                "data": "0x",
            },
            {
                "address": LAYERZERO_ENDPOINT,
                "topics": ["0x" + keccak(text="Other()").hex()],
                "data": "0x",
            },
            {"address": LAYERZERO_ENDPOINT, "topics": [], "data": "0x"},
        ]
        (outbound,) = transport.outbound_messages(
            ETHEREUM, [*noise, packet_sent_log(LAYERZERO_ENDPOINT, packet)]
        )
        assert outbound == OutboundMessage(
            CrosschainTransportKind.STARGATE_LAYERZERO,
            GUID,
            ETHEREUM,
            BASE,
            STARGATE_EXECUTOR,
            STARGATE_EXECUTOR,
            message,
            0,
            Packet.decode(packet),
        )
        (delivery,) = transport.delivery_calls(outbound)
        assert delivery.to == STARGATE_EXECUTOR
        assert delivery.from_ == LAYERZERO_ENDPOINT
        assert delivery.label.startswith("lz_receive:")
        origin, guid, delivered, _, _ = decode(
            ["(uint32,bytes32,uint64)", "bytes32", "bytes", "address", "bytes"],
            delivery.data[4:],
        )
        assert origin == (ETHEREUM_EID, address_to_bytes32(STARGATE_EXECUTOR), 4)
        assert (guid, delivered) == (GUID, message)

    def test_taxi_message_credits_tokens_then_composes(self):
        transport = stargate_transport()
        envelope = _envelope(5)
        packet = _packet_bytes(
            nonce=7,
            src_eid=BASE_EID,
            sender=BASE_TOKEN_MESSAGING,
            dst_eid=ETHEREUM_EID,
            receiver=ETHEREUM_TOKEN_MESSAGING,
            guid=GUID,
            message=_taxi(999_414, envelope),
        )
        (outbound,) = transport.outbound_messages(
            BASE, [packet_sent_log(LAYERZERO_ENDPOINT, packet)]
        )
        assert outbound.dst_chain_id == ETHEREUM
        assert outbound.receiver == STARGATE_EXECUTOR
        assert outbound.sender == STARGATE_EXECUTOR
        assert outbound.payload == envelope
        assert outbound.token_amount == 999_414
        credit, compose = transport.delivery_calls(outbound)
        assert credit == DeliveryCall(
            ETHEREUM_USDC,
            TRANSFER_SELECTOR
            + encode(["address", "uint256"], [STARGATE_EXECUTOR, 999_414]),
            ETHEREUM_STARGATE_USDC_POOL,
            f"token_credit:{STARGATE_EXECUTOR}",
        )
        assert compose.to == STARGATE_EXECUTOR
        assert compose.from_ == LAYERZERO_ENDPOINT
        from_, guid, message, _, _ = decode(
            ["address", "bytes32", "bytes", "address", "bytes"], compose.data[4:]
        )
        assert from_ == ETHEREUM_STARGATE_USDC_POOL.lower()
        assert guid == GUID
        assert message[:8] == (7).to_bytes(8, "big")
        assert message[8:12] == BASE_EID.to_bytes(4, "big")
        assert int.from_bytes(message[12:44], "big") == 999_414
        assert message[44:76] == address_to_bytes32(STARGATE_EXECUTOR)
        assert message[76:] == envelope

    def test_decimal_conversion_and_token_source_override(self):
        chain = stargate_transport().chain(BASE)
        assert chain.credit_source == BASE_STARGATE_USDC_POOL
        wide = StargateTransport(
            [
                StargateChain_(chain_id=ETHEREUM, eid=ETHEREUM_EID),
                StargateChain_(
                    chain_id=BASE,
                    eid=BASE_EID,
                    local_decimals=18,
                    token_source=STARGATE_EXECUTOR,
                ),
            ]
        )
        packet = _packet_bytes(
            nonce=1,
            src_eid=ETHEREUM_EID,
            sender=ETHEREUM_TOKEN_MESSAGING,
            dst_eid=BASE_EID,
            receiver=BASE_TOKEN_MESSAGING,
            guid=GUID,
            message=_taxi(5, _envelope(5)),
        )
        (outbound,) = wide.outbound_messages(
            ETHEREUM, [packet_sent_log(LAYERZERO_ENDPOINT, packet)]
        )
        assert outbound.token_amount == 5 * 10**12
        assert wide.delivery_calls(outbound)[0].from_ == STARGATE_EXECUTOR

    def test_rejects_unconfigured_or_inconsistent_packets(self):
        transport = stargate_transport()
        unknown_dst = _packet_bytes(
            nonce=1,
            src_eid=ETHEREUM_EID,
            sender=STARGATE_EXECUTOR,
            dst_eid=30999,
            receiver=STARGATE_EXECUTOR,
            guid=GUID,
            message=b"",
        )
        with pytest.raises(ValueError, match="unconfigured LayerZero eid"):
            transport.outbound_messages(
                ETHEREUM, [packet_sent_log(LAYERZERO_ENDPOINT, unknown_dst)]
            )
        wrong_src = _packet_bytes(
            nonce=1,
            src_eid=BASE_EID,
            sender=STARGATE_EXECUTOR,
            dst_eid=BASE_EID,
            receiver=STARGATE_EXECUTOR,
            guid=GUID,
            message=b"",
        )
        with pytest.raises(ValueError, match="src eid"):
            transport.outbound_messages(
                ETHEREUM, [packet_sent_log(LAYERZERO_ENDPOINT, wrong_src)]
            )
        wrong_asset = _packet_bytes(
            nonce=1,
            src_eid=ETHEREUM_EID,
            sender=ETHEREUM_TOKEN_MESSAGING,
            dst_eid=BASE_EID,
            receiver=BASE_TOKEN_MESSAGING,
            guid=GUID,
            message=b"\x01" + (2).to_bytes(2, "big") + _taxi(1, b"")[3:],
        )
        with pytest.raises(ValueError, match="taxi asset id"):
            transport.outbound_messages(
                ETHEREUM, [packet_sent_log(LAYERZERO_ENDPOINT, wrong_asset)]
            )

    def test_wrappers_and_chain_ids(self):
        transport = stargate_transport()
        assert isinstance(
            transport.executor(STARGATE_EXECUTOR), StargateCrosschainExecutor
        )
        assert isinstance(
            transport.dispatcher(STARGATE_EXECUTOR), StargateCrosschainDispatcher
        )
        assert {ETHEREUM, BASE} <= transport.chain_ids
        assert transport.transport_kind == CrosschainTransportKind.STARGATE_LAYERZERO

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("local_decimals", -1),
            ("local_decimals", 256),
            ("shared_decimals", -1),
            ("shared_decimals", 256),
        ],
    )
    def test_rejects_decimals_outside_uint8(self, field, value):
        with pytest.raises(ValueError, match=rf"{field} must fit uint8"):
            StargateChain_(chain_id=ETHEREUM, eid=ETHEREUM_EID, **{field: value})

    def test_rejects_local_decimals_below_shared_decimals(self):
        with pytest.raises(ValueError, match="local_decimals 5 must be greater than"):
            StargateChain_(
                chain_id=ETHEREUM,
                eid=ETHEREUM_EID,
                local_decimals=5,
                shared_decimals=6,
            )

    @pytest.mark.parametrize("asset_id", [0, 0x10000])
    def test_rejects_asset_id_outside_uint16(self, asset_id):
        with pytest.raises(ValueError, match="asset_id must be between 1 and 65535"):
            StargateChain_(
                chain_id=ETHEREUM,
                eid=ETHEREUM_EID,
                asset_id=asset_id,
            )

    def test_rejects_mixed_shared_decimals(self):
        with pytest.raises(ValueError, match="same shared_decimals.*1: 6, 8453: 5"):
            StargateTransport(
                [
                    StargateChain_(chain_id=ETHEREUM, eid=ETHEREUM_EID),
                    StargateChain_(
                        chain_id=BASE,
                        eid=BASE_EID,
                        local_decimals=6,
                        shared_decimals=5,
                    ),
                ]
            )

    def test_rejects_duplicate_chain_ids(self):
        with pytest.raises(ValueError, match="duplicate Stargate chain_id 1"):
            StargateTransport(
                [
                    StargateChain_(chain_id=ETHEREUM, eid=ETHEREUM_EID),
                    StargateChain_(chain_id=ETHEREUM, eid=BASE_EID),
                ]
            )

    def test_rejects_duplicate_eids(self):
        with pytest.raises(
            ValueError,
            match=f"LayerZero eid {ETHEREUM_EID} configured for chains 1 and 8453",
        ):
            StargateTransport(
                [
                    StargateChain_(chain_id=ETHEREUM, eid=ETHEREUM_EID),
                    StargateChain_(chain_id=BASE, eid=ETHEREUM_EID),
                ]
            )


def StargateChain_(**overrides):
    defaults = dict(
        endpoint=LAYERZERO_ENDPOINT,
        token_messaging=ETHEREUM_TOKEN_MESSAGING
        if overrides.get("chain_id") == ETHEREUM
        else BASE_TOKEN_MESSAGING,
        stargate_pool=ETHEREUM_STARGATE_USDC_POOL
        if overrides.get("chain_id") == ETHEREUM
        else BASE_STARGATE_USDC_POOL,
        token=ETHEREUM_USDC if overrides.get("chain_id") == ETHEREUM else BASE_USDC,
        asset_id=1,
        local_decimals=6,
        shared_decimals=6,
    )
    return StargateChain(**{**defaults, **overrides})


class TestCcipTransport:
    def test_message_with_token_transfer(self):
        transport = ccip_transport()
        payload = encode(["uint8", "uint8", "bytes"], [1, 1, b"\x77" * 32])
        encoded = encode_message_v1(
            source_selector=ETHEREUM_CHAIN_SELECTOR,
            dest_selector=BASE_CHAIN_SELECTOR,
            sender=STARGATE_EXECUTOR,
            receiver=STARGATE_EXECUTOR,
            data=payload,
            transfer=(100_000, BASE_USDC),
        )
        message_id = keccak(encoded)
        log = ccip_message_sent_log(
            encoded,
            dest_selector=BASE_CHAIN_SELECTOR,
            sender=STARGATE_EXECUTOR,
            message_id=message_id,
        )
        (outbound,) = transport.outbound_messages(
            ETHEREUM, [{"address": ETHEREUM_USDC, "topics": [], "data": "0x"}, log]
        )
        assert outbound.message_id == message_id
        assert (outbound.src_chain_id, outbound.dst_chain_id) == (ETHEREUM, BASE)
        assert outbound.receiver == STARGATE_EXECUTOR
        assert outbound.token_amount == 100_000
        assert outbound.payload == payload
        credit, receive = transport.delivery_calls(outbound)
        # CCIP chains in the fixtures name no holder: the synthetic source pays.
        assert credit.from_ == SYNTHETIC_TOKEN_SOURCE
        assert credit.to == BASE_USDC
        assert credit.gas is None
        assert receive.to == STARGATE_EXECUTOR
        assert receive.from_ == BASE_CCIP_ROUTER
        assert receive.gas is not None and receive.gas > 1_000_000
        (delivered,) = decode(
            ["(bytes32,uint64,bytes,bytes,(address,uint256)[])"], receive.data[4:]
        )
        assert delivered == (
            message_id,
            ETHEREUM_CHAIN_SELECTOR,
            encode(["address"], [STARGATE_EXECUTOR]),
            payload,
            ((BASE_USDC.lower(), 100_000),),
        )

    def test_plain_message_has_single_delivery_call(self):
        transport = ccip_transport()
        encoded = encode_message_v1(
            source_selector=BASE_CHAIN_SELECTOR,
            dest_selector=ETHEREUM_CHAIN_SELECTOR,
            sender=STARGATE_EXECUTOR,
            receiver=STARGATE_EXECUTOR,
            data=b"ack",
        )
        log = ccip_message_sent_log(
            encoded,
            dest_selector=ETHEREUM_CHAIN_SELECTOR,
            sender=STARGATE_EXECUTOR,
            message_id=keccak(encoded),
        )
        (outbound,) = transport.outbound_messages(BASE, [log])
        assert outbound.token_amount == 0
        (receive,) = transport.delivery_calls(outbound)
        assert (
            receive.from_ == BASE_CCIP_ROUTER
            if False
            else receive.from_ == transport.chain(ETHEREUM).router
        )
        # The Router forwards exactly ccipReceiveGasLimit (1,000,000 in the
        # fixture); the transaction adds the calldata's intrinsic gas on top.
        zeros = receive.data.count(0)
        intrinsic = 21_000 + 4 * zeros + 16 * (len(receive.data) - zeros)
        assert receive.gas == 1_000_000 + intrinsic
        with pytest.raises(TypeError, match="decoded MessageV1"):
            transport.delivery_calls(replace(outbound, raw=None))

    def test_rejects_token_transfer_between_different_decimals(self):
        from ipor_fusion.crosschain import CcipChain, CcipTransport

        transport = CcipTransport(
            [
                CcipChain(
                    ETHEREUM,
                    ETHEREUM_CHAIN_SELECTOR,
                    ETHEREUM_CCIP_ROUTER,
                    ETHEREUM_USDC,
                    6,
                    on_ramps=frozenset({CCIP_ON_RAMP}),
                ),
                CcipChain(
                    BASE,
                    BASE_CHAIN_SELECTOR,
                    BASE_CCIP_ROUTER,
                    BASE_USDC,
                    18,
                    on_ramps=frozenset({CCIP_ON_RAMP}),
                ),
            ]
        )
        encoded = encode_message_v1(
            source_selector=ETHEREUM_CHAIN_SELECTOR,
            dest_selector=BASE_CHAIN_SELECTOR,
            sender=STARGATE_EXECUTOR,
            receiver=STARGATE_EXECUTOR,
            data=b"",
            transfer=(100_000, BASE_USDC),
        )
        log = ccip_message_sent_log(
            encoded,
            dest_selector=BASE_CHAIN_SELECTOR,
            sender=STARGATE_EXECUTOR,
            message_id=keccak(encoded),
        )

        with pytest.raises(
            ValueError,
            match="equal token decimals.*src 1: 6, dst 8453: 18",
        ):
            transport.outbound_messages(ETHEREUM, [log])

    @pytest.mark.parametrize("local_decimals", [-1, 256])
    def test_rejects_invalid_local_decimals(self, local_decimals):
        from ipor_fusion.crosschain import CcipChain

        with pytest.raises(ValueError, match="local_decimals must fit uint8"):
            CcipChain(
                ETHEREUM,
                ETHEREUM_CHAIN_SELECTOR,
                BASE_CCIP_ROUTER,
                ETHEREUM_USDC,
                local_decimals,
                on_ramps=frozenset({CCIP_ON_RAMP}),
            )

    def test_rejects_duplicate_chain_ids(self):
        from ipor_fusion.crosschain import CcipChain, CcipTransport

        chains = [
            CcipChain(
                ETHEREUM,
                ETHEREUM_CHAIN_SELECTOR,
                ETHEREUM_CCIP_ROUTER,
                ETHEREUM_USDC,
                6,
                on_ramps=frozenset({CCIP_ON_RAMP}),
            ),
            CcipChain(
                ETHEREUM,
                BASE_CHAIN_SELECTOR,
                BASE_CCIP_ROUTER,
                BASE_USDC,
                6,
                on_ramps=frozenset({CCIP_ON_RAMP}),
            ),
        ]
        with pytest.raises(ValueError, match="duplicate CCIP chain_id 1"):
            CcipTransport(chains)

    def test_rejects_duplicate_chain_selectors(self):
        from ipor_fusion.crosschain import CcipChain, CcipTransport

        chains = [
            CcipChain(
                ETHEREUM,
                ETHEREUM_CHAIN_SELECTOR,
                ETHEREUM_CCIP_ROUTER,
                ETHEREUM_USDC,
                6,
                on_ramps=frozenset({CCIP_ON_RAMP}),
            ),
            CcipChain(
                BASE,
                ETHEREUM_CHAIN_SELECTOR,
                BASE_CCIP_ROUTER,
                BASE_USDC,
                6,
                on_ramps=frozenset({CCIP_ON_RAMP}),
            ),
        ]
        with pytest.raises(
            ValueError,
            match=(
                f"CCIP chain_selector {ETHEREUM_CHAIN_SELECTOR} configured for "
                "chains 1 and 8453"
            ),
        ):
            CcipTransport(chains)

    def test_rejects_wrong_selector_or_token(self):
        transport = ccip_transport()
        foreign = encode_message_v1(
            source_selector=1,
            dest_selector=BASE_CHAIN_SELECTOR,
            sender=STARGATE_EXECUTOR,
            receiver=STARGATE_EXECUTOR,
            data=b"",
        )
        with pytest.raises(ValueError, match="source selector"):
            transport.outbound_messages(
                ETHEREUM,
                [
                    ccip_message_sent_log(
                        foreign,
                        dest_selector=BASE_CHAIN_SELECTOR,
                        sender=STARGATE_EXECUTOR,
                        message_id=keccak(foreign),
                    )
                ],
            )
        unknown = encode_message_v1(
            source_selector=ETHEREUM_CHAIN_SELECTOR,
            dest_selector=7,
            sender=STARGATE_EXECUTOR,
            receiver=STARGATE_EXECUTOR,
            data=b"",
        )
        with pytest.raises(ValueError, match="unconfigured selector"):
            transport.outbound_messages(
                ETHEREUM,
                [
                    ccip_message_sent_log(
                        unknown,
                        dest_selector=7,
                        sender=STARGATE_EXECUTOR,
                        message_id=keccak(unknown),
                    )
                ],
            )
        wrong_token = encode_message_v1(
            source_selector=ETHEREUM_CHAIN_SELECTOR,
            dest_selector=BASE_CHAIN_SELECTOR,
            sender=STARGATE_EXECUTOR,
            receiver=STARGATE_EXECUTOR,
            data=b"",
            transfer=(1, ETHEREUM_USDC),
        )
        with pytest.raises(ValueError, match="CCIP transfer of"):
            transport.outbound_messages(
                ETHEREUM,
                [
                    ccip_message_sent_log(
                        wrong_token,
                        dest_selector=BASE_CHAIN_SELECTOR,
                        sender=STARGATE_EXECUTOR,
                        message_id=keccak(wrong_token),
                    )
                ],
            )

    def test_wrappers(self):
        transport = ccip_transport()
        assert isinstance(transport.executor(STARGATE_EXECUTOR), CcipCrosschainExecutor)
        assert isinstance(
            transport.dispatcher(STARGATE_EXECUTOR), CcipCrosschainDispatcher
        )
        assert transport.transport_kind == CrosschainTransportKind.CHAINLINK_CCIP


# ── Relay simulator ────────────────────────────────────────────────────────

CHAIN_A = ChainId(1)
CHAIN_B = ChainId(2)
RECEIVER = to_checksum_address("0x4444444444444444444444444444444444444444")
SENDER = to_checksum_address("0x5555555555555555555555555555555555555555")


class TestCcipOnRamps:
    def _chain(self, on_ramps):
        return CcipChain(
            BASE,
            BASE_CHAIN_SELECTOR,
            BASE_CCIP_ROUTER,
            BASE_USDC,
            6,
            on_ramps=on_ramps,
        )

    @pytest.mark.parametrize(
        "on_ramps", [(), [ZERO_ADDRESS], [OTHER_ON_RAMP, ZERO_ADDRESS]]
    )
    def test_a_chain_needs_on_ramps_other_than_zero(self, on_ramps):
        with pytest.raises(ValueError, match="on_ramps needs"):
            self._chain(on_ramps)

    def test_addresses_are_compared_checksummed(self):
        chain = self._chain([CCIP_ON_RAMP.lower()])
        assert chain.on_ramps == frozenset({CCIP_ON_RAMP})

    def test_read_from_the_router_at_the_block_of_the_context(self):
        ramps = {1: CCIP_ON_RAMP, 2: OTHER_ON_RAMP}
        ctx = MagicMock()
        ctx.call.side_effect = lambda to, data, *args: encode(
            ["address"], [ramps[int.from_bytes(data[4:], "big")]]
        )
        assert ccip_on_ramps(ctx, BASE_CCIP_ROUTER, [1, 2]) == {
            CCIP_ON_RAMP,
            OTHER_ON_RAMP,
        }
        for call in ctx.call.call_args_list:
            assert call.args[0] == BASE_CCIP_ROUTER
            assert call.args[1][:4] == function_signature_to_4byte_selector(
                "getOnRamp(uint64)"
            )

    def test_a_lane_the_router_does_not_serve_is_refused(self):
        ctx = MagicMock()
        ctx.call.return_value = encode(["address"], [ZERO_ADDRESS])
        with pytest.raises(ValueError, match="no lane towards 7"):
            ccip_on_ramps(ctx, BASE_CCIP_ROUTER, [7])


class ScriptedTransport(CrosschainTransport):
    """Messages are logs whose data is ``dst_chain_id (1 byte) || message_id (32)``."""

    transport_kind = CrosschainTransportKind.STARGATE_LAYERZERO

    @property
    def chain_ids(self):
        return frozenset({CHAIN_A, CHAIN_B})

    def outbound_messages(self, src_chain_id, logs):
        out = []
        for log in logs:
            raw = log_bytes(log["data"])
            out.append(
                OutboundMessage(
                    self.transport_kind,
                    raw[1:33],
                    src_chain_id,
                    ChainId(raw[0]),
                    SENDER,
                    RECEIVER,
                    raw[33:],
                )
            )
        return out

    def delivery_calls(self, message):
        return [
            DeliveryCall(
                RECEIVER,
                b"\xde\xad" + message.message_id,
                SENDER,
                f"deliver:{message.message_id[:1].hex()}",
                gas=50_000,
            )
        ]

    def executor(self, ctx, address):
        raise NotImplementedError

    def dispatcher(self, ctx, address):
        raise NotImplementedError

    def supply_fuse(self, address):
        raise NotImplementedError

    def command_fuse(self, address):
        raise NotImplementedError


def _message_log(dst: int, message_id: bytes) -> dict:
    return {
        "address": RECEIVER,
        "topics": [],
        "data": "0x" + bytes([dst]).hex() + message_id.hex(),
    }


class ScriptedNode(SimulateNode):
    """Answers each simulated call with canned logs per (chain, call index)."""

    def __init__(self, chain_id: int, script: dict[int, list[dict]]):
        super().__init__()
        self.chain = chain_id
        self.script = script

    def answer(self, index, _block, _call):
        return ok_result(32, self.script.get(index, []))


class TestCrosschainSimulator:
    @pytest.mark.parametrize(
        ("max_rounds", "settles"), [(2, False), (3, True), (4, True)]
    )
    def test_relay_round_trips_and_deduplicates(self, max_rounds, settles):
        m1, m2 = b"\x01" * 32, b"\x02" * 32
        # Chain A: its first call emits m1 -> B. Chain B: delivering m1 (its first call) emits m2 -> A.
        rpc_a = ScriptedNode(CHAIN_A, {0: [_message_log(CHAIN_B, m1)]})
        rpc_b = ScriptedNode(CHAIN_B, {0: [_message_log(CHAIN_A, m2)]})
        sim = CrosschainSimulator(ScriptedTransport())
        chain_a = sim.add_chain(CHAIN_A, rpc_a, block=100, vault=RECEIVER, alpha=SENDER)
        sim.add_chain(CHAIN_B, rpc_b, block=200)
        sim.fund_native(CHAIN_B, RECEIVER, 10**18)
        chain_a.add_call(Call(to=RECEIVER, data=b"\x00"), from_=SENDER, label="kick")
        probe = sim.observe(
            CHAIN_A,
            Call(to=RECEIVER, data=b"\x01", output_types=["uint256"]),
            label="probe",
        )

        if not settles:
            with pytest.raises(
                SimulationRunError, match=f"did not settle within {max_rounds} rounds"
            ):
                sim.relay(max_rounds=max_rounds)
            return

        results = sim.relay(max_rounds=max_rounds)

        assert set(results) == {CHAIN_A, CHAIN_B}
        assert [m.message_id for m in sim.delivered] == [m1, m2]
        assert probe.value == 32
        labels_b = [c.label for c in results[CHAIN_B].calls]
        assert labels_b == ["deliver:01"]
        labels_a = [c.label for c in results[CHAIN_A].calls]
        assert labels_a == ["kick", "probe", "deliver:02"]
        # Chain A ran twice (kick, then with the delivery); chain B once. Every
        # replay re-sent the full call list and the native override reached B.
        assert len(rpc_a.payloads) == 2
        assert len(rpc_b.payloads) == 1
        overrides = rpc_b.payloads[0][0]["blockStateCalls"][0]["stateOverrides"]
        assert overrides[RECEIVER] == {"balance": hex(10**18)}
        (delivery,) = rpc_b.payloads[0][0]["blockStateCalls"][0]["calls"]
        assert delivery["gas"] == hex(50_000)
        assert sim.results is results or dict(sim.results) == results
        assert (
            sim.transport.transport_kind == CrosschainTransportKind.STARGATE_LAYERZERO
        )

    def test_relay_gives_up_on_endless_traffic(self):
        counter = iter(range(1, 100))

        class Endless(ScriptedNode):
            def answer(self, index, block, call):
                target = CHAIN_B if self.chain == CHAIN_A else CHAIN_A
                logs = [_message_log(target, bytes([next(counter)]) * 32)]
                return ok_result(32, logs if index == 0 else ())

        rpc_a, rpc_b = Endless(CHAIN_A, {}), Endless(CHAIN_B, {})
        sim = CrosschainSimulator(ScriptedTransport())
        sim.add_chain(CHAIN_A, rpc_a, block=100).add_call(
            Call(to=RECEIVER, data=b""), from_=SENDER
        )
        sim.add_chain(CHAIN_B, rpc_b, block=200)
        with pytest.raises(SimulationRunError, match="did not settle within 3 rounds"):
            sim.relay(max_rounds=3)

    def test_message_to_missing_chain_is_an_error(self):
        rpc_a = ScriptedNode(CHAIN_A, {0: [_message_log(CHAIN_B, b"\x09" * 32)]})
        sim = CrosschainSimulator(ScriptedTransport())
        sim.add_chain(CHAIN_A, rpc_a, block=100).add_call(
            Call(to=RECEIVER, data=b""), from_=SENDER
        )
        with pytest.raises(ValueError, match="was not added to the simulator"):
            sim.relay()

    def test_add_chain_validation_and_empty_relay(self):
        sim = CrosschainSimulator(ScriptedTransport())
        with pytest.raises(ValueError, match="requires a numeric block pin"):
            sim.add_chain(CHAIN_A, ScriptedNode(CHAIN_A, {}), block="latest")
        with pytest.raises(ValueError, match="not configured on the transport"):
            sim.add_chain(ChainId(3), ScriptedNode(3, {}), block=300)
        sim.add_chain(CHAIN_A, ScriptedNode(CHAIN_A, {}), block=100)
        with pytest.raises(ValueError, match="already added"):
            sim.add_chain(CHAIN_A, ScriptedNode(CHAIN_A, {}), block=100)
        assert sim.chain(CHAIN_A).has_calls is False
        assert sim.relay(max_rounds=0) == {}
        sim.chain(CHAIN_A).add_call(Call(to=RECEIVER, data=b""), from_=SENDER)
        with pytest.raises(SimulationRunError, match="did not settle within 0 rounds"):
            sim.relay(max_rounds=0)


class TestSyntheticTokenSource:
    def test_ccip_chain_without_a_holder_credits_from_the_synthetic_source(self):
        from ipor_fusion.crosschain import (
            SYNTHETIC_TOKEN_SOURCE,
            CcipChain,
            CcipTransport,
        )

        chain = CcipChain(
            chain_id=BASE,
            chain_selector=15971525489660198786,
            router=BASE_CCIP_ROUTER,
            token=BASE_USDC,
            local_decimals=6,
            on_ramps=frozenset({CCIP_ON_RAMP}),
        )
        assert chain.credit_source == SYNTHETIC_TOKEN_SOURCE
        transport = CcipTransport([chain])
        assert transport.synthetic_credit_tokens(BASE) == (BASE_USDC,)
        with_holder = CcipChain(
            chain_id=BASE,
            chain_selector=15971525489660198786,
            router=BASE_CCIP_ROUTER,
            token=BASE_USDC,
            local_decimals=6,
            token_source=STARGATE_EXECUTOR,
            on_ramps=frozenset({CCIP_ON_RAMP}),
        )
        assert CcipTransport([with_holder]).synthetic_credit_tokens(BASE) == ()

    def test_simulator_funds_the_synthetic_source_when_the_chain_is_added(self):
        from eth_abi import encode
        from eth_utils import keccak

        from ipor_fusion.crosschain import (
            SYNTHETIC_TOKEN_SOURCE,
            CcipChain,
            CcipTransport,
            CrosschainSimulator,
        )

        synthetic_key = (
            "0x"
            + keccak(encode(["address", "uint256"], [SYNTHETIC_TOKEN_SOURCE, 0])).hex()
        )
        second_holder_key = (
            "0x" + keccak(encode(["address", "uint256"], [STARGATE_EXECUTOR, 0])).hex()
        )

        class TokenNode(SimulateNode):
            """USDC with its balances at slot 0; answers the slot probe."""

            def answer(self, _index, block, call):
                if len(call["input"]) != 2 + 8 + 64:  # not balanceOf(address)
                    return ok_result(0)
                overrides = block.get("stateOverrides", {}).get(BASE_USDC, {})
                holder = to_checksum_address("0x" + call["input"][-40:])
                key = keccak(encode(["address", "uint256"], [holder, 0])).hex()
                return ok_result(
                    int(overrides.get("stateDiff", {}).get("0x" + key, "0x0"), 16)
                )

        rpc = TokenNode()
        transport = CcipTransport(
            [
                CcipChain(
                    chain_id=BASE,
                    chain_selector=15971525489660198786,
                    router=BASE_CCIP_ROUTER,
                    token=BASE_USDC,
                    local_decimals=6,
                    on_ramps=frozenset({CCIP_ON_RAMP}),
                )
            ]
        )
        sim = CrosschainSimulator(transport).add_chain(BASE, rpc, block=1)
        sim.next_block()
        sim.with_erc20_balance(BASE_USDC, STARGATE_EXECUTOR, 42, slot=0)
        sim.observe(Call(to=BASE_USDC, data=b"\x00" * 4, output_types=["uint256"]))
        sim.run()
        entry = rpc.payloads[-1][0]["blockStateCalls"][0]
        assert entry["stateOverrides"][BASE_USDC]["stateDiff"] == {
            synthetic_key: "0x" + (2**96).to_bytes(32, "big").hex(),
            second_holder_key: "0x" + (42).to_bytes(32, "big").hex(),
        }


def _intrinsic(data: bytes) -> int:
    return 21_000 + sum(4 if byte == 0 else 16 for byte in data)


class TestStargateDeliveryGas:
    """A delivery gets the gas the packet's executor options name, repeated
    options added up and other compose indices and workers left out."""

    @settings(derandomize=True)
    @given(
        receive=st.lists(st.integers(1, 2**24), max_size=3),
        compose=st.lists(st.tuples(st.sampled_from((0, 1)), st.integers(1, 2**24))),
        value=st.sampled_from((0, 1)),
    )
    def test_the_delivery_gets_the_gas_of_the_options(self, receive, compose, value):
        options = OptionsBuilder.new_options()
        for gas in receive:
            options = options.add_executor_lz_receive_option(gas, value)
        for index, gas in compose:
            options = options.add_executor_lz_compose_option(index, gas, value)
        # A DVN option (worker 2) and a native drop carry no executor gas.
        blob = bytes(options.add_executor_native_drop_option(1, STARGATE_EXECUTOR))
        blob += b"\x02\x00\x02\x00\x01"

        plain = self._delivery(
            STARGATE_EXECUTOR, ETHEREUM_EID, BASE_EID, _envelope(9), blob
        )
        token = self._delivery(
            BASE_TOKEN_MESSAGING,
            BASE_EID,
            ETHEREUM_EID,
            _taxi(5, _envelope(5)),
            blob,
        )

        expected_compose = sum(gas for index, gas in compose if index == 0)
        for call, gas in ((plain, sum(receive)), (token, expected_compose)):
            assert call.gas == (gas + _intrinsic(call.data) if gas else None)

    @pytest.mark.parametrize(
        "options",
        [
            b"\x00\x01" + bytes(32),
            bytes(OptionsBuilder.new_options().add_executor_lz_receive_option(1))[:-1],
            b"\x00\x03\x01\x00\x00",
            b"\x00\x03\x01\x00\x03\x01\x00\x00",
        ],
        ids=["legacy", "truncated", "empty-option", "short-gas"],
    )
    def test_unreadable_options_are_refused(self, options):
        with pytest.raises(ValueError, match="option"):
            self._delivery(
                STARGATE_EXECUTOR, ETHEREUM_EID, BASE_EID, _envelope(9), options
            )

    @staticmethod
    def _delivery(sender, src_eid, dst_eid, message, options) -> DeliveryCall:
        transport = stargate_transport()
        packet = _packet_bytes(
            nonce=1,
            src_eid=src_eid,
            sender=sender,
            dst_eid=dst_eid,
            receiver=STARGATE_EXECUTOR,
            guid=GUID,
            message=message,
        )
        chain = ETHEREUM if src_eid == ETHEREUM_EID else BASE
        (outbound,) = transport.outbound_messages(
            chain, [packet_sent_log(LAYERZERO_ENDPOINT, packet, options)]
        )
        return transport.delivery_calls(outbound)[-1]
