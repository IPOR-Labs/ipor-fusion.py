"""A ``CCIPMessageSent`` log counts only when the source chain's OnRamp emitted
it."""

from __future__ import annotations

import logging

from _crosschain import (
    BASE,
    BASE_CHAIN_SELECTOR,
    ETHEREUM,
    ETHEREUM_CHAIN_SELECTOR,
    STARGATE_EXECUTOR,
    ccip_transport,
)
from eth_utils import keccak, to_checksum_address
from test_crosschain_encoding import ccip_message_sent_log, encode_message_v1

OTHER = to_checksum_address("0x" + "66" * 20)


def _sent(data: bytes) -> dict:
    """The log of the trusted OnRamp for one message."""
    encoded = encode_message_v1(
        source_selector=ETHEREUM_CHAIN_SELECTOR,
        dest_selector=BASE_CHAIN_SELECTOR,
        sender=STARGATE_EXECUTOR,
        receiver=STARGATE_EXECUTOR,
        data=data,
    )
    return ccip_message_sent_log(
        encoded,
        dest_selector=BASE_CHAIN_SELECTOR,
        sender=STARGATE_EXECUTOR,
        message_id=keccak(encoded),
    )


def _payloads(logs: list[dict]) -> list[bytes]:
    return [m.payload for m in ccip_transport().outbound_messages(ETHEREUM, logs)]


def test_a_log_of_another_contract_is_skipped_and_named(caplog):
    other = _sent(b"other") | {"address": OTHER.lower()}
    with caplog.at_level(logging.WARNING):
        assert _payloads([other, _sent(b"real")]) == [b"real"]
    assert OTHER in caplog.text


def test_it_is_skipped_before_decoding():
    other = _sent(b"other") | {"address": OTHER, "data": "0x"}
    assert _payloads([other, _sent(b"real")]) == [b"real"]


def test_it_does_not_replace_the_message_with_the_same_id():
    real = _sent(b"real")
    other = _sent(b"other")
    other["address"], other["topics"][3] = OTHER, real["topics"][3]
    messages = ccip_transport().outbound_messages(ETHEREUM, [other, real])
    assert [(m.message_id.hex(), m.payload) for m in messages] == [
        (real["topics"][3][2:], b"real")
    ]
    assert BASE == messages[0].dst_chain_id
