"""HyperlendSubstrateLib packing agreement at every declared field width."""

from _substrate_packing import _address, _raw, _uint
from hypothesis import example, given
from hypothesis import strategies as st

from ipor_fusion.substrates import SubstrateInfo, decode_substrate
from ipor_fusion.types import MarketId

_MARKET = MarketId(63)


@example(address=1)
@example(address=(1 << 160) - 1)
@given(address=_uint(160).filter(bool))
def test_every_nonzero_address_word_is_an_asset(address: int) -> None:
    assert decode_substrate(_raw(address), _MARKET) == SubstrateInfo(
        address=_address(address), type_label="ASSET"
    )


@example(value=0)
@example(value=(1 << 64) - 1)
@given(value=_uint(64))
def test_every_64_bit_value_is_a_max_ltv(value: int) -> None:
    raw = _raw((1 << 248) | value)
    assert decode_substrate(raw, _MARKET) == SubstrateInfo(
        raw_hex=raw, type_label="MAX_LTV", extra={"max_ltv_wad": str(value)}
    )


@given(bit=st.integers(min_value=64, max_value=247), value=_uint(64))
def test_every_reserved_bit_makes_a_max_ltv_an_error(bit: int, value: int) -> None:
    raw = _raw((1 << 248) | (1 << bit) | value)
    info = decode_substrate(raw, _MARKET)
    assert info == SubstrateInfo(raw_hex=raw, type_label="MAX_LTV", is_error=True)


@given(bit=st.integers(min_value=160, max_value=247), address=_uint(160))
def test_every_dirty_bit_of_a_tag_zero_word_is_no_asset(bit: int, address: int) -> None:
    raw = _raw((1 << bit) | address)
    assert decode_substrate(raw, _MARKET) == SubstrateInfo(
        raw_hex=raw, type_label="noncanonical", is_error=True
    )


@given(tag=st.integers(min_value=2, max_value=255), payload=_uint(248))
def test_every_unknown_tag_is_an_error_without_an_address(
    tag: int, payload: int
) -> None:
    raw = _raw((tag << 248) | payload)
    assert decode_substrate(raw, _MARKET) == SubstrateInfo(
        raw_hex=raw, type_label=f"type={tag}", is_error=True
    )


def test_the_zero_word_is_no_asset() -> None:
    assert decode_substrate(_raw(0), _MARKET) == SubstrateInfo(
        raw_hex=_raw(0), type_label="noncanonical", is_error=True
    )
