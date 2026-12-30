"""The decoders of crosschain logs and messages take bytes a contract chose.

Property: over arbitrary bytes, only ``ValueError`` and ``eth_abi``'s
``DecodingError`` leave them.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest
from eth_abi import encode
from eth_abi.exceptions import DecodingError
from hypothesis import example, given, settings
from hypothesis import strategies as st

from ipor_fusion.core.contract import _abi_decode
from ipor_fusion.crosschain import messages
from ipor_fusion.crosschain.ccip import codec, events
from ipor_fusion.crosschain.ccip.codec import (
    _EVENT_DATA_TYPES,
    CCIP_MESSAGE_SENT_TOPIC,
    CcipMessageSent,
    MessageV1,
)
from ipor_fusion.crosschain.ccip.events import CCIP_EVENT_TOPICS, decode_ccip_event
from ipor_fusion.crosschain.messages import (
    COMMAND_TUPLE_TYPE,
    BusinessAction,
    Command,
    ccip_envelope_version,
    decode_ccip_envelope,
    decode_command,
    decode_envelope,
    envelope_version,
)
from ipor_fusion.crosschain.stargate import layerzero
from ipor_fusion.crosschain.stargate.layerzero import Packet, TaxiMessage

REFUSALS = (ValueError, DecodingError)


def _word(value: int) -> bytes:
    return value.to_bytes(32, "big")


# Words that act as offsets, lengths and counts, up to past the index range.
_WORDS = st.sampled_from(
    [0, 1, 2, 32, 64, 96, 128, 160, 224, 2**32, 2**63 - 1, 2**63, 2**255, 2**256 - 1]
).map(_word)
_BYTES = st.one_of(
    st.binary(max_size=200),
    st.builds(
        lambda words, tail: b"".join(words) + tail,
        st.lists(st.one_of(_WORDS, st.binary(min_size=32, max_size=32)), max_size=12),
        st.binary(max_size=40),
    ),
)

# Lengths past the index range, behind offsets that are in range.
_PACKET_SENT = _word(96) + _word(128) + _word(0) + _word(2**256 - 1) + _word(0)
_ENVELOPE = _word(1) + _word(1) + _word(96) + _word(2**63 - 1)
_SENT = _word(0) * 2 + _word(160) + _word(192) + _word(224) + _word(2**63) * 3


def _sent_log(data: bytes) -> dict:
    topics = [CCIP_MESSAGE_SENT_TOPIC, _word(1), _word(2), _word(3)]
    return {"topics": topics, "data": data}


def _event(topic: bytes) -> Callable[[bytes], object]:
    return lambda data: decode_ccip_event(
        {"address": "0x" + "11" * 20, "topics": [topic], "data": data}
    )


_MESSAGE = MessageV1(1, 2, 3, 4, 5, b"", b"", b"", b"", b"", b"", b"", (), b"")

DECODERS: dict[str, Callable[[bytes], object]] = {
    "packet-log": lambda data: Packet.from_log({"data": data}),
    "packet": Packet.decode,
    "taxi": TaxiMessage.decode,
    "sent-log": lambda data: CcipMessageSent.from_log(_sent_log(data)),
    "message-v1": MessageV1.decode,
    "sender": lambda data: replace(_MESSAGE, sender=data).sender_address,
    "receiver": lambda data: replace(_MESSAGE, receiver=data).receiver_address,
    "envelope": decode_envelope,
    "ccip-envelope": decode_ccip_envelope,
    "envelope-version": envelope_version,
    "ccip-envelope-version": ccip_envelope_version,
    "command": decode_command,
    **{
        f"action-{action.name}": lambda data, action=action: Command(
            action, data
        ).decode_action_data()
        for action in BusinessAction
    },
    **{
        f"event-{spec.name}-{topic[:4].hex()}": _event(topic)
        for topic, spec in CCIP_EVENT_TOPICS.items()
    },
}


@pytest.mark.parametrize("decoder", DECODERS)
@settings(derandomize=True, max_examples=150, deadline=None)
@given(data=_BYTES)
@example(_PACKET_SENT)
@example(_ENVELOPE)
@example(_SENT)
@example(_word(32) + _word(2**256 - 1))
@example(_word(32) * 4 + _word(2**63))
def test_only_the_documented_refusals_leave_a_decoder(decoder, data):
    try:
        DECODERS[decoder](data)
    except REFUSALS:
        pass


def _zero(abi_type: str) -> object:
    """A small valid value of ``abi_type``, one element in an array."""
    if abi_type.endswith("[]"):
        return [_zero(abi_type[:-2])]
    if abi_type.startswith("("):
        return tuple(_zero(part) for part in abi_type[1:-1].split(","))
    if abi_type == "address":
        return "0x" + "11" * 20
    if abi_type == "bool":
        return False
    if abi_type == "bytes":
        return b"x"
    if abi_type.startswith("bytes"):
        return bytes(int(abi_type[5:]))
    return 1


def _valid(types: list[str]) -> bytes:
    return encode(types, [_zero(abi_type) for abi_type in types])


# A valid answer of every decoder whose types hold an offset or a length.
_VALID: dict[str, bytes] = {
    "packet-log": _valid(["bytes", "bytes", "address"]),
    "sent-log": _valid(_EVENT_DATA_TYPES),
    "envelope": _valid(["uint8", "uint8", "bytes"]),
    "ccip-envelope": _valid(["uint8", "uint8", "bytes"]),
    "command": _valid([COMMAND_TUPLE_TYPE]),
    **{
        f"event-{spec.name}-{topic[:4].hex()}": _valid(list(spec.types))
        for topic, spec in CCIP_EVENT_TOPICS.items()
    },
}


@pytest.mark.parametrize("decoder", _VALID)
def test_a_valid_encoding_is_read_past_the_abi_stage(decoder, monkeypatch):
    read = []

    def spy(types, data):
        read.append(_abi_decode(types, data))
        return read[-1]

    for module in (messages, codec, events, layerzero):
        monkeypatch.setattr(module, "_abi_decode", spy)
    # The values themselves may still be refused, by a later check.
    try:
        DECODERS[decoder](_VALID[decoder])
    except ValueError:
        pass
    assert read


@pytest.mark.parametrize("decoder", _VALID)
def test_a_huge_offset_or_length_in_any_word_is_refused(decoder):
    valid = _VALID[decoder]
    for start in range(0, len(valid), 32):
        for huge in (2**62, 2**63 - 1, 2**256 - 1):
            data = valid[:start] + _word(huge) + valid[start + 32 :]
            try:
                DECODERS[decoder](data)
            except REFUSALS:
                pass
