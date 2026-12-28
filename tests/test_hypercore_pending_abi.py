"""The v11 ``HyperCorePendingReader.pendingState()`` payload, decoded from
words built by hand.

Property: for any value of every field within its Solidity width, the 29
words a static ``PendingStateResult`` encodes to (``HyperCorePendingLib
.PendingAction`` at contracts revision ``e0dbbdeb``, then the reader's five
trailing fields; each field one right-aligned word) decode to exactly those
values. The widths below are copied from the Solidity, not from the SDK's
``PENDING_STATE_TYPE``, so a field the SDK declares too narrow fails here.
"""

from __future__ import annotations

import pytest
from eth_abi import encode
from eth_abi.exceptions import DecodingError
from eth_utils import to_checksum_address
from hypothesis import given
from hypothesis import strategies as st

from ipor_fusion.hypercore import HyperCorePendingReader, HyperCorePendingState
from ipor_fusion.types import ZERO_ADDRESS

# (field, Solidity type) in declaration order; None names a field the SDK
# reads but does not keep (the deprecated slots).
_FIELDS: list[tuple[str | None, str]] = [
    ("pending_until", "uint64"),
    ("enqueued_l1_block", "uint64"),
    ("enqueued_evm_block", "uint64"),
    ("action_class", "uint8"),
    (None, "uint8"),  # deprecatedSettlementMode
    (None, "uint8"),  # deprecatedReportedResult
    (None, "uint64"),  # deprecatedResultL1Block
    ("action_id", "uint24"),
    ("payload_hash", "bytes32"),
    (None, "bool"),  # deprecatedRefreshing
    ("cached_value_wad", "uint256"),
    ("action_nonce", "uint256"),
    ("effect_kind", "uint8"),
    ("effect_token_index", "uint64"),
    ("effect_evm_asset", "address"),
    ("timeout_at", "uint64"),
    ("expected_balance", "uint256"),
    ("last_order_l1_block", "uint64"),
    ("effect_rewards_manager", "address"),
    ("effect_rewards_update_balance_timestamp", "uint32"),
    ("expected_rewards_raw_sum", "uint256"),
    ("expected_rewards_vested_sum", "uint256"),
    ("effect_rewards_transferred_tokens", "uint128"),
    ("effect_rewards_last_update_balance", "uint128"),
    # PendingStateResult after the struct
    ("pending", "bool"),
    ("settled", "bool"),
    ("current_l1_block", "uint64"),
    ("current_timestamp", "uint64"),
    ("l1_block_available", "bool"),
]
_READER = to_checksum_address("0x" + "43" * 20)


def _word(solidity_type: str, value: object) -> bytes:
    if solidity_type == "bytes32":
        assert isinstance(value, bytes) and len(value) == 32
        return value
    if solidity_type == "address":
        assert isinstance(value, str)
        return bytes(12) + bytes.fromhex(value[2:])
    if solidity_type == "bool":
        return int(bool(value)).to_bytes(32, "big")
    assert isinstance(value, int)
    return value.to_bytes(32, "big")


def _strategy(solidity_type: str) -> st.SearchStrategy[object]:
    if solidity_type == "bytes32":
        return st.binary(min_size=32, max_size=32)
    if solidity_type == "address":
        return st.binary(min_size=20, max_size=20).map(
            lambda raw: to_checksum_address("0x" + raw.hex())
        )
    if solidity_type == "bool":
        return st.booleans()
    bits = int(solidity_type.removeprefix("uint"))
    top = (1 << bits) - 1
    return st.one_of(st.sampled_from([0, 1, top]), st.integers(0, top))


def _decode(values: list[object]) -> HyperCorePendingState:
    payload = b"".join(
        _word(solidity_type, value)
        for (_, solidity_type), value in zip(_FIELDS, values, strict=True)
    )
    assert len(payload) == 29 * 32
    raw = encode(["(bytes)"], [(payload,)])
    return HyperCorePendingReader(ZERO_ADDRESS, _READER).pending_state().decode(raw)


def _kept(state: HyperCorePendingState, name: str) -> object:
    value = getattr(state, name)
    return value.value if name in ("action_class", "effect_kind") else value


def _assert_round_trip(values: list[object]) -> None:
    state = _decode(values)
    for (name, _), value in zip(_FIELDS, values, strict=True):
        if name is not None:
            assert _kept(state, name) == value, name


def _extreme(solidity_type: str, *, high: bool) -> object:
    if solidity_type == "bytes32":
        return (b"\xff" if high else b"\x00") * 32
    if solidity_type == "address":
        return to_checksum_address("0x" + ("ff" if high else "00") * 20)
    if solidity_type == "bool":
        return high
    return (1 << int(solidity_type.removeprefix("uint"))) - 1 if high else 0


def test_every_field_at_its_maximum_width_decodes():
    _assert_round_trip([_extreme(t, high=True) for _, t in _FIELDS])


@given(st.tuples(*(_strategy(solidity_type) for _, solidity_type in _FIELDS)))
def test_any_payload_within_the_solidity_widths_round_trips(values):
    _assert_round_trip(list(values))


def test_a_rewards_counter_past_uint128_is_refused():
    # A word the uint128 counter cannot hold is no answer of the reader; it
    # must not decode as some other value.
    values = [_extreme(t, high=False) for _, t in _FIELDS]
    index = [name for name, _ in _FIELDS].index("effect_rewards_transferred_tokens")
    values[index] = 1 << 128
    with pytest.raises(DecodingError):
        _decode(values)
