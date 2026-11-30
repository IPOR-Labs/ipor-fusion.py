"""Canonical substrate words agree with the Solidity enum and grant predicates."""

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from ipor_fusion import SubstrateInfo, decode_substrate
from ipor_fusion.types import MarketId

ENUM_LABELS = {
    32: ("UNDEFINED", "Gauge", "Pool"),
    36: ("UNDEFINED", "GAUGE", "POOL", "TOKEN"),
    39: ("UNDEFINED", "ZAPPER", "REGISTRY"),
    45: (
        "UNDEFINED",
        "M_TOKEN",
        "DEPOSIT_VAULT",
        "REDEMPTION_VAULT",
        "INSTANT_REDEMPTION_VAULT",
        "ASSET",
    ),
}


def _rejected(info: SubstrateInfo, raw: bytes) -> None:
    assert info.is_error
    assert info.raw_hex == "0x" + raw.hex()
    assert info.address is None
    assert info.extra == {}


@pytest.mark.parametrize("market", ENUM_LABELS)
@settings(max_examples=25)
@example(address=bytes(20))
@example(address=b"\xff" * 20)
@given(address=st.binary(min_size=20, max_size=20))
def test_every_enum_byte(market: int, address: bytes) -> None:
    labels = ENUM_LABELS[market]
    for tag in range(256):
        raw = bytes(11) + bytes([tag]) + address
        info = decode_substrate(raw, MarketId(market))
        if tag < len(labels):
            assert not info.is_error
            assert info.type_label == labels[tag]
            assert info.address == "0x" + address.hex()
            assert info.extra == {}
        else:
            _rejected(info, raw)


@pytest.mark.parametrize("market", ENUM_LABELS)
@settings(max_examples=25)
@example(address=bytes(20))
@example(address=b"\xff" * 20)
@given(address=st.binary(min_size=20, max_size=20))
def test_every_reserved_enum_bit(market: int, address: bytes) -> None:
    for tag in range(len(ENUM_LABELS[market])):
        for bit in range(168, 256):
            raw = ((1 << bit) | (tag << 160) | int.from_bytes(address, "big")).to_bytes(
                32, "big"
            )
            _rejected(decode_substrate(raw, MarketId(market)), raw)


@settings(max_examples=25)
@example(payload=bytes(24))
@example(payload=b"\xff" * 24)
@given(payload=st.binary(min_size=24, max_size=24))
def test_every_aave_type_and_flag_byte(payload: bytes) -> None:
    for tag in range(256):
        raw = bytes([tag]) + payload + bytes(7)
        info = decode_substrate(raw, MarketId(49))
        if tag != 1:
            _rejected(info, raw)
    for flags in range(256):
        raw = b"\x01" + payload + bytes([flags]) + bytes(6)
        info = decode_substrate(raw, MarketId(49))
        if flags > 3:
            _rejected(info, raw)
        else:
            assert not info.is_error
            assert info.type_label == "AAVE_V4_RESERVE"
            assert info.address == "0x" + payload[:20].hex()
            assert info.extra == {
                "reserve_id": str(int.from_bytes(payload[20:], "big")),
                "is_collateral": str(flags in (1, 3)),
                "can_borrow": str(flags in (2, 3)),
            }


@settings(max_examples=25)
@example(payload=bytes(24))
@example(payload=b"\xff" * 24)
@given(payload=st.binary(min_size=24, max_size=24))
def test_every_aave_reserved_bit(payload: bytes) -> None:
    for flags in range(4):
        for bit in range(48):
            raw = b"\x01" + payload + bytes([flags]) + (1 << bit).to_bytes(6, "big")
            _rejected(decode_substrate(raw, MarketId(49)), raw)
