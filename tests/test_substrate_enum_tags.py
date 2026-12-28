"""Solidity enum bounds apply before decoding a typed substrate's payload."""

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from ipor_fusion.substrates import SubstrateInfo, decode_substrate
from ipor_fusion.types import MarketId, parse_hex_address


@pytest.mark.parametrize("market", [12, 42, 43, 1202])
@example(payload=bytes(31))
@example(payload=b"\xff" * 31)
@given(payload=st.binary(min_size=31, max_size=31))
def test_type248_every_enum_byte(market: int, payload: bytes) -> None:
    labels = ("Unknown", "Token", "Target", "Slippage")
    if market in (42, 43):
        labels = ("Unknown", "Token", "Slippage")
    for tag in range(256):
        raw = "0x" + (bytes([tag]) + payload).hex()
        expected = SubstrateInfo(raw_hex=raw, type_label="noncanonical", is_error=True)
        # Bytes 1..11: everything between the tag and the address.
        dirty = any(payload[:11])
        if market in (12, 1202) and tag == 0 and not any(payload[:11]):
            # A plain address word, the selector-less grant of the other layout.
            expected = SubstrateInfo(
                address=parse_hex_address("0x" + payload[-20:].hex())
            )
        elif (
            market in (12, 1202)
            and not any(payload[3:11])
            and (any(payload[:3]) or tag >= len(labels))
        ):
            # The other layout of these markets: selector<<224 | target.
            expected = SubstrateInfo(
                address=parse_hex_address("0x" + payload[-20:].hex()),
                type_label="Target",
                extra={"selector": raw[:10]},
            )
        elif tag < len(labels) and not (
            dirty
            # OdosSwapperFuse matches the exact Token word; a type byte of zero
            # is ignored by the swapper libraries.
            and (
                (market == 42 and labels[tag] != "Slippage")
                or (market in (12, 1202) and tag == 0)
            )
        ):
            label = labels[tag]
            expected = (
                SubstrateInfo(
                    raw_hex=raw,
                    type_label=label,
                    extra={"slippage": str(int.from_bytes(payload, "big"))},
                )
                if label == "Slippage"
                else SubstrateInfo(
                    address=parse_hex_address("0x" + payload[-20:].hex()),
                    type_label=label,
                )
            )
        assert decode_substrate(raw, MarketId(market)) == expected


@pytest.mark.parametrize(("market", "last_tag"), [(40, 2), (50, 8), (54, 2)])
@example(payload=bytes(31))
@example(payload=b"\xff" * 31)
@given(payload=st.binary(min_size=31, max_size=31))
def test_rejected_enum_tags_are_errors(
    market: int, last_tag: int, payload: bytes
) -> None:
    for tag in range(last_tag + 1, 256):
        raw = "0x" + (bytes([tag]) + payload).hex()
        assert decode_substrate(raw, MarketId(market)) == SubstrateInfo(
            raw_hex=raw, type_label=f"type={tag}", is_error=True
        )
