"""LayerZero V2 and Stargate V2 wire codecs used by the Stargate transport.

Pure byte layouts, sourced from the libraries vendored in the contracts repo;
names follow those libraries:

- ``OptionsBuilder`` mirrors ``OptionsBuilder.sol`` (type-3 options).
- ``EnforcedOptionParam`` / ``encode_enforced_options`` build the
  ``abi.encode(EnforcedOptionParam[])`` blob ``registerChain`` takes.
- ``Packet`` reads the ``PacketV1Codec`` layout carried by the endpoint's
  ``PacketSent(bytes encodedPayload, bytes options, address sendLibrary)``.
- ``TaxiMessage`` reads ``TaxiCodec`` (the Stargate V2 message inside a
  packet sent by the ``TokenMessaging`` OApp).
- ``encode_oft_compose_msg`` is ``OFTComposeMsgCodec.encode``, the message a
  Stargate pool hands to ``endpoint.sendCompose`` on delivery.
- ``lz_receive_calldata`` / ``lz_compose_calldata`` build the ``lzReceive``
  and ``lzCompose`` calls the endpoint makes into a receiver, so a simulation
  can impersonate it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from eth_typing import ChecksumAddress
from eth_utils import keccak, to_checksum_address

from ipor_fusion.abi_encoding import address_bytes, encode
from ipor_fusion.core.address import _validate_not_zero_address
from ipor_fusion.core.contract import _abi_decode, _encode_calldata
from ipor_fusion.core.logs import RawLog
from ipor_fusion.crosschain.logs import log_bytes
from ipor_fusion.types import (
    ZERO_ADDRESS,
    Amount,
    LayerZeroEid,
    MessageId,
    StargateAssetId,
)

_TYPE_3 = b"\x00\x03"
_EXECUTOR_WORKER_ID = 1
_OPTION_TYPE_LZRECEIVE = 1
_OPTION_TYPE_NATIVE_DROP = 2
_OPTION_TYPE_LZCOMPOSE = 3
_PACKET_VERSION = 1
_MSG_TYPE_TAXI = 1

#: topic0 of ``ILayerZeroEndpointV2.PacketSent``.
PACKET_SENT_TOPIC: bytes = keccak(text="PacketSent(bytes,bytes,address)")


def _uint(value: int, bits: int, name: str) -> bytes:
    if not 0 <= value < (1 << bits):
        raise ValueError(f"{name} out of range for uint{bits}: {value}")
    return value.to_bytes(bits // 8, "big")


def address_to_bytes32(address: ChecksumAddress) -> bytes:
    """``AddressCast.toBytes32``: left-pad a 20-byte address to 32 bytes."""
    return bytes(12) + address_bytes(address)


def bytes32_to_address(value: bytes) -> ChecksumAddress:
    """``AddressCast.toAddress``: the address in the low 20 bytes."""
    if len(value) != 32 or value[:12] != bytes(12):
        raise ValueError(f"not a left-padded address: 0x{value.hex()}")
    return to_checksum_address(value[12:])


@dataclass(frozen=True, slots=True)
class OptionsBuilder:
    """Immutable type-3 options builder (``OptionsBuilder.sol``).

    Each method returns a new instance; ``bytes(options)`` yields the blob::

        OptionsBuilder.new_options()
            .add_executor_lz_receive_option(250_000)
            .add_executor_lz_compose_option(0, 1_500_000)
    """

    data: bytes = _TYPE_3

    def __bytes__(self) -> bytes:
        return self.data

    @classmethod
    def new_options(cls) -> OptionsBuilder:
        """``newOptions()``: the bare type-3 header."""
        return cls()

    def add_executor_lz_receive_option(
        self, gas: int, value: int = 0
    ) -> OptionsBuilder:
        """``addExecutorLzReceiveOption(gas, value)``."""
        option = _uint(gas, 128, "gas")
        if value:
            option += _uint(value, 128, "value")
        return self._add_executor_option(_OPTION_TYPE_LZRECEIVE, option)

    def add_executor_native_drop_option(
        self, amount: int, receiver: ChecksumAddress
    ) -> OptionsBuilder:
        """``addExecutorNativeDropOption(amount, receiver)``."""
        _validate_not_zero_address(receiver, "receiver")
        return self._add_executor_option(
            _OPTION_TYPE_NATIVE_DROP,
            _uint(amount, 128, "amount") + address_to_bytes32(receiver),
        )

    def add_executor_lz_compose_option(
        self, index: int, gas: int, value: int = 0
    ) -> OptionsBuilder:
        """``addExecutorLzComposeOption(index, gas, value)``; Stargate taxi
        deliveries compose at index 0."""
        option = _uint(index, 16, "index") + _uint(gas, 128, "gas")
        if value:
            option += _uint(value, 128, "value")
        return self._add_executor_option(_OPTION_TYPE_LZCOMPOSE, option)

    def _add_executor_option(self, option_type: int, option: bytes) -> OptionsBuilder:
        return OptionsBuilder(
            self.data
            + bytes([_EXECUTOR_WORKER_ID])
            + _uint(len(option) + 1, 16, "option length")
            + bytes([option_type])
            + option
        )


@dataclass(frozen=True, slots=True)
class EnforcedOptionParam:
    """``IOAppOptionsType3.EnforcedOptionParam``: options an OApp enforces on
    every send of ``msg_type`` to ``eid``. The executor's command lane is
    ``msg_type`` 1 and must carry a non-zero ``lzReceive`` gas; the compose
    (asset) lane is 2."""

    eid: LayerZeroEid
    msg_type: int
    options: bytes | OptionsBuilder

    def as_tuple(self) -> tuple[int, int, bytes]:
        return (self.eid, self.msg_type, bytes(self.options))


def encode_enforced_options(params: Sequence[EnforcedOptionParam]) -> bytes:
    """``abi.encode(EnforcedOptionParam[])``, the blob ``registerChain`` takes."""
    if not params:
        raise ValueError("params must not be empty")
    return encode(["(uint32,uint16,bytes)[]"], [[p.as_tuple() for p in params]])


@dataclass(frozen=True, slots=True)
class Packet:
    """One ``PacketV1Codec`` packet: the payload of a ``PacketSent`` event."""

    nonce: int
    src_eid: LayerZeroEid
    sender: ChecksumAddress
    dst_eid: LayerZeroEid
    receiver: ChecksumAddress
    guid: MessageId
    message: bytes
    #: The send options of the ``PacketSent`` event; empty for a bare packet.
    options: bytes = b""

    @classmethod
    def decode(cls, encoded: bytes) -> Packet:
        if len(encoded) < 113 or encoded[0] != _PACKET_VERSION:
            raise ValueError("not a version-1 LayerZero packet")
        return cls(
            nonce=int.from_bytes(encoded[1:9], "big"),
            src_eid=LayerZeroEid(int.from_bytes(encoded[9:13], "big")),
            sender=bytes32_to_address(encoded[13:45]),
            dst_eid=LayerZeroEid(int.from_bytes(encoded[45:49], "big")),
            receiver=bytes32_to_address(encoded[49:81]),
            guid=MessageId(encoded[81:113]),
            message=encoded[113:],
        )

    @classmethod
    def from_log(cls, log: RawLog) -> Packet:
        """Decode the packet inside a ``PacketSent`` log (raw dict with hex fields)."""
        encoded_payload, options, _send_library = _abi_decode(
            ["bytes", "bytes", "address"], log_bytes(log["data"])
        )
        return replace(cls.decode(bytes(encoded_payload)), options=bytes(options))


@dataclass(frozen=True, slots=True)
class ExecutorGas:
    """The destination gas the LayerZero executor is paid to supply, 0 where
    the options name none. ``lz_compose`` is that of compose index 0."""

    lz_receive: int = 0
    lz_compose: int = 0


def executor_gas(options: bytes) -> ExecutorGas:
    """Read the gas of type-3 ``options``; repeated options add up, as the
    executor's fee library adds them. Options of other workers (DVNs) are
    skipped; ``ValueError`` for another or a truncated encoding."""
    if not options:
        return ExecutorGas()
    if not options.startswith(_TYPE_3):
        raise ValueError(f"not type-3 LayerZero options: 0x{options.hex()}")
    receive = compose = 0
    offset = len(_TYPE_3)
    while offset < len(options):
        worker = options[offset]
        start = offset + 3
        end = start + int.from_bytes(options[offset + 1 : start], "big")
        if end <= start or end > len(options):
            raise ValueError(f"truncated LayerZero options: 0x{options.hex()}")
        option_type, params = options[start], options[start + 1 : end]
        offset = end
        if worker != _EXECUTOR_WORKER_ID:
            continue
        if option_type == _OPTION_TYPE_LZRECEIVE:
            receive += _option_gas(params, at=0)
        elif option_type == _OPTION_TYPE_LZCOMPOSE:
            gas = _option_gas(params, at=2)
            if int.from_bytes(params[:2], "big") == 0:
                compose += gas
    return ExecutorGas(receive, compose)


def _option_gas(params: bytes, *, at: int) -> int:
    """The ``uint128 gas`` at ``at``, optionally followed by a ``uint128
    value``."""
    if len(params) - at not in (16, 32):
        raise ValueError(f"malformed executor option: 0x{params.hex()}")
    return int.from_bytes(params[at : at + 16], "big")


@dataclass(frozen=True, slots=True)
class TaxiMessage:
    """A Stargate V2 taxi message (``TaxiCodec.decodeTaxi``), as carried by a
    ``TokenMessaging`` packet. ``compose_msg`` is the raw compose payload
    ``composeFrom (bytes32) || message`` or empty."""

    asset_id: StargateAssetId
    receiver: ChecksumAddress
    amount_sd: Amount
    compose_msg: bytes

    @classmethod
    def decode(cls, message: bytes) -> TaxiMessage:
        if len(message) < 43 or message[0] != _MSG_TYPE_TAXI:
            raise ValueError("not a Stargate taxi message")
        return cls(
            asset_id=StargateAssetId(int.from_bytes(message[1:3], "big")),
            receiver=bytes32_to_address(message[3:35]),
            amount_sd=Amount(int.from_bytes(message[35:43], "big")),
            compose_msg=message[43:],
        )

    @property
    def compose_from(self) -> ChecksumAddress | None:
        """``OFTComposeMsgCodec.composeFrom``: who supplied the compose payload."""
        return bytes32_to_address(self.compose_msg[:32]) if self.compose_msg else None

    @property
    def compose_payload(self) -> bytes:
        """The compose payload without its ``composeFrom`` prefix."""
        return self.compose_msg[32:] if self.compose_msg else b""


def encode_oft_compose_msg(
    *, nonce: int, src_eid: LayerZeroEid, amount_ld: int, compose_msg: bytes
) -> bytes:
    """``OFTComposeMsgCodec.encode(nonce, srcEid, amountLD, composeMsg)``: the
    message the endpoint passes to ``lzCompose`` after a Stargate delivery.
    ``compose_msg`` is ``composeFrom || payload`` as carried by the taxi."""
    return (
        _uint(nonce, 64, "nonce")
        + _uint(src_eid, 32, "src_eid")
        + _uint(amount_ld, 256, "amount_ld")
        + compose_msg
    )


def lz_receive_calldata(
    *,
    src_eid: LayerZeroEid,
    sender: ChecksumAddress,
    nonce: int,
    guid: MessageId,
    message: bytes,
    executor: ChecksumAddress = ZERO_ADDRESS,
    extra_data: bytes = b"",
) -> bytes:
    """``lzReceive(Origin, guid, message, executor, extraData)`` as the endpoint calls it."""
    return _encode_calldata(
        "lzReceive((uint32,bytes32,uint64),bytes32,bytes,address,bytes)",
        (src_eid, address_to_bytes32(sender), nonce),
        guid,
        message,
        executor,
        extra_data,
    )


def lz_compose_calldata(
    *,
    from_: ChecksumAddress,
    guid: MessageId,
    message: bytes,
    executor: ChecksumAddress = ZERO_ADDRESS,
    extra_data: bytes = b"",
) -> bytes:
    """``lzCompose(from, guid, message, executor, extraData)`` as the endpoint calls it."""
    return _encode_calldata(
        "lzCompose(address,bytes32,bytes,address,bytes)",
        from_,
        guid,
        message,
        executor,
        extra_data,
    )
