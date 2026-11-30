from eth_typing import HexAddress
from hypothesis import strategies as st

from ipor_fusion.types import parse_hex_address


def _uint(bits: int) -> st.SearchStrategy[int]:
    return st.one_of(
        st.sampled_from([0, 1, 1 << (bits - 1), (1 << bits) - 1]),
        st.integers(min_value=0, max_value=(1 << bits) - 1),
    )


def _raw(word: int) -> str:
    return f"0x{word:064x}"


def _address(value: int) -> HexAddress:
    return parse_hex_address(f"0x{value:040x}")
