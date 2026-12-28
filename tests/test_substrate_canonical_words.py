"""Canonical substrate words agree with the Solidity enum and grant predicates."""

import pytest
from hypothesis import assume, example, given, settings
from hypothesis import strategies as st

from ipor_fusion import SubstrateInfo, decode_substrate
from ipor_fusion.types import MarketId, parse_hex_address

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


# Canonical words and the bits their Solidity grant check requires to be zero,
# written from the contracts, not from the decoders.
def _word(word: int) -> bytes:
    return word.to_bytes(32, "big")


# isSubstrateAsAssetGranted: the word is uint256(uint160(asset)).
STRICT_PLAIN = [
    *(1, 2, 3, 4, 5, 6, 8, 9, 10, 13, 16, 17, 18, 19, 20, 22, 23, 24, 25, 26, 27),
    *(34, 35, 37, 44, 46, 57, 61, 66, 70, 100_001, 100_020, 400_108, 400_109),
    200_001,
]
# bytes32ToAddress only, or (market 15) no substrate read at all.
LENIENT_PLAIN = [7, 15, 21, 62, 64]


def _padded(address: int, a: int, b: int, market: int) -> tuple[int, list[range]]:
    """``(canonical word, padding bit ranges)`` of one layout of ``market``;
    ``a`` and ``b`` fill its other fields."""
    if market == 38:  # EnsoSubstrateLib: target<<96 | selector<<64
        return (address << 96) | (a << 64), [range(0, 64)]
    if market == 42:  # OdosSubstrateLib: Token<<248 | token
        return (1 << 248) | address, [range(160, 248)]
    if market == 47:  # DolomiteFuseLib: asset<<96 | subAccount<<88 | borrow<<80
        word = (address << 96) | ((a % 256) << 88) | ((b % 2) << 80)
        return word, [range(0, 80), range(81, 88)]
    # ExternalStateSubstrateLib: ASSET, TARGET, BALANCE_ACCOUNT
    tag = (1, 2, 4)[b % 3]
    if tag == 2:
        return (2 << 248) | (a << 160) | address, [range(192, 248)]
    return (tag << 248) | address, [range(160, 248)]


@pytest.mark.parametrize("market", [38, 42, 47, 50])
@example(address=0, a=0, b=0)
@example(address=(1 << 160) - 1, a=(1 << 32) - 1, b=1)
@example(address=1, a=255, b=2)
@given(
    address=st.integers(0, (1 << 160) - 1),
    a=st.integers(0, (1 << 32) - 1),
    b=st.integers(0, 255),
)
def test_any_padding_bit_of_a_typed_word_is_noncanonical(
    market: int, address: int, a: int, b: int
) -> None:
    word, padding = _padded(address, a, b, market)
    info = decode_substrate(_word(word), MarketId(market))
    assert not info.is_error
    assert info.address == f"0x{address:040x}"
    for bit in (bit for span in padding for bit in span):
        raw = _word(word ^ (1 << bit))
        dirty = decode_substrate(raw, MarketId(market))
        _rejected(dirty, raw)
        assert dirty.type_label == "noncanonical"


@pytest.mark.parametrize("market", STRICT_PLAIN)
@settings(max_examples=10)
@example(address=0)
@example(address=(1 << 160) - 1)
@given(address=st.integers(0, (1 << 160) - 1))
def test_any_padding_bit_of_a_strict_plain_word_is_noncanonical(
    market: int, address: int
) -> None:
    info = decode_substrate(_word(address), MarketId(market))
    assert info == SubstrateInfo(address=parse_hex_address(f"0x{address:040x}"))
    for bit in range(160, 256):
        raw = _word(address | (1 << bit))
        dirty = decode_substrate(raw, MarketId(market))
        _rejected(dirty, raw)
        assert dirty.type_label == "noncanonical"


@pytest.mark.parametrize("market", LENIENT_PLAIN)
@example(address=0, upper=1)
@example(address=(1 << 160) - 1, upper=(1 << 96) - 1)
@given(address=st.integers(0, (1 << 160) - 1), upper=st.integers(0, (1 << 96) - 1))
def test_dropped_bits_keep_the_address(market: int, address: int, upper: int) -> None:
    info = decode_substrate(_word((upper << 160) | address), MarketId(market))
    assert info == SubstrateInfo(address=parse_hex_address(f"0x{address:040x}"))


@pytest.mark.parametrize(
    ("market", "tag", "label"),
    [
        # ExternalStateExecutor._applySubstrates masks the low 160 bits.
        (50, 3, "CUSTODIAN"),
        # VeloraSwapperFuse walks the list and decodes the low 160 bits.
        (43, 1, "Token"),
        # So do UniversalTokenSwapperFuse and UniversalTokenSwapperEthFuse.
        (12, 1, "Token"),
        (1202, 2, "Target"),
    ],
)
@example(address=0, padding=(1 << 88) - 1)
@given(address=st.integers(0, (1 << 160) - 1), padding=st.integers(1, (1 << 88) - 1))
def test_typed_words_whose_padding_is_dropped(
    market: int, tag: int, label: str, address: int, padding: int
) -> None:
    raw = _word((tag << 248) | (padding << 160) | address)
    # On the swapper markets a word with bytes 4..11 zero is a selector word.
    assume(market not in (12, 1202) or padding % (1 << 64) != 0)
    info = decode_substrate(raw, MarketId(market))
    assert info == SubstrateInfo(
        address=parse_hex_address(f"0x{address:040x}"), type_label=label
    )


@pytest.mark.parametrize("market", [12, 1202])
@example(address=0)
@example(address=(1 << 160) - 1)
@given(address=st.integers(0, (1 << 160) - 1))
def test_swapper_plain_word_is_a_grant_without_a_type(
    market: int, address: int
) -> None:
    # UniversalTokenSwapperWithVerificationFuse.toBytes32(bytes4(0), target)
    info = decode_substrate(_word(address), MarketId(market))
    assert info == SubstrateInfo(address=parse_hex_address(f"0x{address:040x}"))


@pytest.mark.parametrize("market", [12, 1202])
@example(address=0, padding=1)
@given(address=st.integers(0, (1 << 160) - 1), padding=st.integers(1, (1 << 64) - 1))
def test_swapper_word_with_dirty_padding_and_no_type_is_noncanonical(
    market: int, address: int, padding: int
) -> None:
    raw = _word((padding << 160) | address)
    _rejected(decode_substrate(raw, MarketId(market)), raw)
