"""The HyperCore event mirror: topics pinned to the run's receipts, decoding,
and the receipt shape of every fuse action in the HIP-3 flow fixture."""

from __future__ import annotations

import json
from pathlib import Path
from typing import get_args, get_type_hints

import pytest
from _event_args import assert_event_class_mirrors_spec
from eth_abi import encode
from eth_utils import to_checksum_address
from hexbytes import HexBytes

from ipor_fusion import HyperCoreEventDecodeError
from ipor_fusion.hypercore import (
    HYPERCORE_EVENT_CLASSES,
    HYPERCORE_EVENT_SPECS,
    HYPERCORE_EVENTS,
    HyperCoreActionEnqueuedEvent,
    HyperCoreDepositFuseEnterEvent,
    HyperCoreEvent,
    HyperCoreEventArgs,
    decode_hypercore_event,
    find_hypercore_events,
    hypercore_event_name,
    hypercore_events,
)

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "hypercore_hip3_flow.json").read_text()
)
VAULT = to_checksum_address(FIXTURE["vault"])
CREATED = {
    row["contract"]: to_checksum_address(row["created"])
    for row in FIXTURE["txs"]
    if row["kind"] == "create"
}

# topic0 of the HyperCore events the run's receipts carry (log_topics in the
# fixture), by the step that emitted them.
OBSERVED_TOPICS = {
    "HyperCoreActionEnqueued": "0xc744297f13e13026567ca438c2875ca5df339e35cce57028b712b54bd368d636",
    "HyperCoreDepositFuseEnter": "0x01dffe96335727c004f22bd1070c4f0d772f04e784454c3928a3252e7c31edfd",
}
FUSE_EVENT_BY_STEP = {
    "DepositFuse": "HyperCoreDepositFuseEnter",
    "SendFuse": "HyperCoreSendFuseSendAsset",
    "OrderFuse": "HyperCoreOrderFuseEnter",
    "CancelFuse": "HyperCoreCancelFuseCancelByCloid",
}


def test_topics_match_the_receipts_of_the_run():
    for name, topic in OBSERVED_TOPICS.items():
        assert hypercore_event_name(topic) == name
        assert HYPERCORE_EVENTS[bytes.fromhex(topic[2:])].name == name
    assert hypercore_event_name(b"\x00" * 32) is None


def _fuse_action_rows() -> list[dict]:
    return [
        row
        for row in FIXTURE["txs"]
        if row["kind"] == "call"
        and any(step in row["step"] for step in FUSE_EVENT_BY_STEP)
    ]


@pytest.mark.parametrize("row", _fuse_action_rows(), ids=lambda r: f"n{r['nonce']}")
def test_every_fuse_action_enqueued_one_action_and_emitted_its_fuse_event(row):
    vault_topics = [
        hypercore_event_name(topic)
        for topic, emitter in zip(row["log_topics"], row["log_emitters"], strict=True)
        if to_checksum_address(emitter) == VAULT
    ]
    hypercore = [name for name in vault_topics if name]
    step = next(step for step in FUSE_EVENT_BY_STEP if step in row["step"])
    assert hypercore == [
        FUSE_EVENT_BY_STEP[step],
        "HyperCoreActionEnqueued",
    ] or hypercore == [
        "HyperCoreActionEnqueued",
        FUSE_EVENT_BY_STEP[step],
    ]


def _log(topic: bytes, data: bytes, address=VAULT, index=0) -> dict:
    return {
        "address": address,
        "topics": [HexBytes(topic)],
        "data": HexBytes(data),
        "logIndex": index,
    }


def test_decodes_fuse_and_library_events_from_data_alone():
    deposit = HYPERCORE_EVENTS[
        bytes.fromhex(OBSERVED_TOPICS["HyperCoreDepositFuseEnter"][2:])
    ]
    enqueued = HYPERCORE_EVENTS[
        bytes.fromhex(OBSERVED_TOPICS["HyperCoreActionEnqueued"][2:])
    ]
    fuse = CREATED["HyperCoreDepositFuse"]
    usdc = to_checksum_address(FIXTURE["usdc"])
    receipt = {
        "logs": [
            _log(b"\x11" * 32, b"", index=0),  # not ours
            _log(
                deposit.topic,
                encode(
                    [t for t, _ in deposit.params],
                    [fuse, 0, usdc, 15_000_000, 1_500_000_000],
                ),
                index=1,
            ),
            _log(
                enqueued.topic,
                encode(
                    [t for t, _ in enqueued.params],
                    [
                        7,
                        1,
                        0,
                        1_790_000_002,
                        10**16,
                        1_164_341_828,
                        47_111_884,
                        13,
                        b"\x42" * 32,
                    ],
                ),
                index=2,
            ),
        ]
    }
    events = hypercore_events(receipt)
    assert [e.name for e in events] == [
        "HyperCoreDepositFuseEnter",
        "HyperCoreActionEnqueued",
    ]
    deposit_event, enqueued_event = events
    assert isinstance(deposit_event, HyperCoreEvent)
    assert isinstance(deposit_event, HyperCoreDepositFuseEnterEvent)
    assert isinstance(enqueued_event, HyperCoreActionEnqueuedEvent)
    assert deposit_event.fuse == fuse and deposit_event.emitter == VAULT
    assert deposit_event.name == "HyperCoreDepositFuseEnter"
    assert deposit_event.args["evmAsset"] == usdc
    assert (deposit_event.args["amount"], deposit_event.args["coreWei"]) == (
        15_000_000,
        1_500_000_000,
    )
    assert enqueued_event.fuse is None
    assert enqueued_event.name == "HyperCoreActionEnqueued"
    assert enqueued_event.args["nonce"] == 7 and enqueued_event.args["actionId"] == 13
    assert enqueued_event.args["payloadHash"] == b"\x42" * 32
    assert enqueued_event.log_index == 2
    assert find_hypercore_events(receipt, "HyperCoreActionEnqueued") == [enqueued_event]
    assert decode_hypercore_event(receipt["logs"][0]) is None
    with pytest.raises(ValueError, match="unknown HyperCore event"):
        find_hypercore_events(receipt, "Transfer")


def test_every_spec_has_a_distinct_topic():
    """The event declarations of contracts/fuses/hypercore and its pre-hooks
    at the 2026-10-21 contracts release; the settlement fuse and reporter
    events left with those contracts."""
    assert {spec.name for spec in HYPERCORE_EVENTS.values()} == {
        "HyperCoreDepositFuseEnter",
        "HyperCoreMarginFuseEnter",
        "HyperCoreSendFuseSpotSend",
        "HyperCoreSendFuseSendAsset",
        "HyperCoreOrderFuseEnter",
        "HyperCoreCancelFuseCancelByOid",
        "HyperCoreCancelFuseCancelByCloid",
        "HyperCoreBuilderFeeFuseEnter",
        "HyperCoreActionEnqueued",
        "HyperCoreActionSettled",
    }


@pytest.mark.parametrize("spec", HYPERCORE_EVENT_SPECS, ids=lambda spec: spec.name)
def test_event_class_mirrors_the_spec(spec):
    assert_event_class_mirrors_spec(
        HYPERCORE_EVENT_CLASSES[spec.name], spec.name, spec.params
    )


def _margin_log(**over: object) -> dict:
    spec = next(
        s for s in HYPERCORE_EVENT_SPECS if s.name == "HyperCoreMarginFuseEnter"
    )
    fuse = CREATED["HyperCoreDepositFuse"]
    log: dict = {
        "address": VAULT.lower(),
        "topics": ["0x" + spec.topic.hex()],
        "data": "0x" + encode([t for t, _ in spec.params], [fuse, 5, True]).hex(),
        "blockNumber": "0x2db1f73",
        "transactionHash": "0x" + "fa" * 32,
        "logIndex": "0x3",
    }
    log.update(over)
    return log


def test_a_raw_json_rpc_log_decodes_with_its_identity():
    """The same input contract as the ExternalState decoder: hex text topics,
    data, hash and quantities, as JSON-RPC or an indexer serves them."""
    event = decode_hypercore_event(_margin_log())
    assert event is not None and event.name == "HyperCoreMarginFuseEnter"
    assert event.emitter == VAULT
    assert event.args["usd6"] == 5 and event.args["toPerp"] is True
    assert (event.block_number, event.log_index) == (0x2DB1F73, 3)
    assert event.transaction_hash == "0x" + "fa" * 32


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"data": "0xzz"}, "invalid hex"),
        ({"data": "00"}, "without 0x prefix"),
        ({"data": "0x" + "00" * 31}, "data bytes"),
        ({"address": None}, "emitter"),
        ({"logIndex": True}, "boolean"),
        ({"transactionHash": "0x" + "fa" * 31}, "transactionHash"),
        ({"topics": [_margin_log()["topics"][0], "0x" + "00" * 32]}, "indexed"),
    ],
)
def test_a_recognized_topic_with_malformed_parts_raises_the_declared_error(
    change, match
):
    with pytest.raises(HyperCoreEventDecodeError, match=match):
        decode_hypercore_event(_margin_log(**change))
    assert issubclass(HyperCoreEventDecodeError, ValueError)


@pytest.mark.parametrize("topic", ["0xzz", "11" * 32, 12345, b"\x01" * 31])
def test_a_value_that_cannot_be_a_topic_is_not_ours(topic):
    assert hypercore_event_name(topic) is None
    assert decode_hypercore_event(_margin_log(topics=[topic])) is None
    assert decode_hypercore_event(_margin_log(topics=[])) is None


def test_a_registered_topic_needs_its_0x_prefix():
    spec = HYPERCORE_EVENT_SPECS[0]
    assert hypercore_event_name(spec.topic.hex()) is None
    assert hypercore_event_name("0x" + spec.topic.hex()) == spec.name


def test_every_spec_has_an_event_class():
    assert set(HYPERCORE_EVENT_CLASSES) == {spec.name for spec in HYPERCORE_EVENT_SPECS}


def test_the_args_alias_lists_every_event_class_args_type():
    used = {
        get_type_hints(event_class)["args"]
        for event_class in HYPERCORE_EVENT_CLASSES.values()
    }
    assert set(get_args(HyperCoreEventArgs)) == used
