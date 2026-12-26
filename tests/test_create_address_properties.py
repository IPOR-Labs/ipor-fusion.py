"""Property: the address a simulated deployment is predicted at is the one web3
derives from the same sender and nonce."""

from __future__ import annotations

from eth_utils import to_checksum_address
from hypothesis import example, given
from hypothesis import strategies as st
from web3.utils.address import get_create_address

from ipor_fusion.core.simulation import _create_address

# EIP-2681 caps an account's nonce below 2**64 - 1.
_NONCES = st.one_of(st.integers(0, 300), st.integers(0, 2**64 - 2))


@given(st.binary(min_size=20, max_size=20), _NONCES)
@example(bytes(20), 0)
@example(b"\xff" * 20, 0x7F)
@example(b"\xff" * 20, 0x80)
@example(b"\xff" * 20, 0xFF)
@example(b"\xff" * 20, 0x100)
@example(b"\xff" * 20, 2**64 - 2)
def test_the_address_is_the_one_web3_derives(sender: bytes, nonce: int) -> None:
    address = to_checksum_address(sender)
    assert _create_address(address, nonce) == get_create_address(address, nonce)
