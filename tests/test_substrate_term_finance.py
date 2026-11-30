"""Term Finance's strict address keys and opaque collateral-pair keys."""

from hypothesis import example, given
from hypothesis import strategies as st

from ipor_fusion.substrates import SubstrateInfo, decode_substrate
from ipor_fusion.types import MarketId, parse_hex_address


def test_repo_token_holding_regression() -> None:
    servicer = parse_hex_address("0x" + "5e" * 20)
    raw = "0x02" + "00" * 11 + servicer[2:]
    assert decode_substrate(raw, MarketId(52)) == SubstrateInfo(
        address=servicer, type_label="REPO_TOKEN_HOLDING"
    )


@example(padding=0, address=0)
@example(padding=0, address=(1 << 160) - 1)
@example(padding=(1 << 88) - 1, address=(1 << 160) - 1)
@given(
    padding=st.integers(min_value=0, max_value=(1 << 88) - 1),
    address=st.integers(min_value=0, max_value=(1 << 160) - 1),
)
def test_term_finance_every_tag_and_padding(padding: int, address: int) -> None:
    for tag in range(256):
        raw = "0x" + bytes([tag]).hex() + padding.to_bytes(11, "big").hex()
        raw += address.to_bytes(20, "big").hex()
        expected = SubstrateInfo(raw_hex=raw, type_label=f"type={tag}", is_error=True)
        if tag == 1:
            expected = SubstrateInfo(raw_hex=raw, type_label="COLLATERAL_TOKEN")
        elif tag in (0, 2) and padding == 0:
            expected = SubstrateInfo(
                address=parse_hex_address(f"0x{address:040x}"),
                type_label="SERVICER" if tag == 0 else "REPO_TOKEN_HOLDING",
            )
        assert decode_substrate(raw, MarketId(52)) == expected
