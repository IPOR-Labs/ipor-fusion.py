import pytest
from eth_utils import to_checksum_address
from hypothesis import example, given
from hypothesis import strategies as st

from ipor_fusion.fuses.morpho import (
    MorphoBorrowFuse,
    MorphoCollateralFuse,
    MorphoSupplyFuse,
)
from ipor_fusion.readers.morpho import MorphoReader
from ipor_fusion.readers.morpho_vault_contracts import (
    MorphoVaultContract,
    PublicAllocatorContract,
)
from ipor_fusion.types import Amount, MorphoBlueMarketId, parse_morpho_market_id

_ADDRESS = to_checksum_address("0x1111111111111111111111111111111111111111")
_SUPPLY = MorphoSupplyFuse(_ADDRESS)
_BORROW = MorphoBorrowFuse(_ADDRESS)
_COLLATERAL = MorphoCollateralFuse(_ADDRESS)
_READER = MorphoReader(_ADDRESS)
_AMOUNT = {"amount": Amount(1)}
_METHODS = (
    (_SUPPLY.supply, _AMOUNT, 4),
    (_SUPPLY.withdraw, _AMOUNT, 4),
    (_BORROW.borrow, _AMOUNT, 4),
    (_BORROW.repay, _AMOUNT, 4),
    (_COLLATERAL.supply_collateral, _AMOUNT, 4),
    (_COLLATERAL.withdraw_collateral, _AMOUNT, 4),
    (_READER.market, {}, 4),
    (_READER.market_params, {}, 4),
    (_READER.position, {"user": _ADDRESS}, 4),
    (MorphoVaultContract(_ADDRESS).config, {}, 4),
    (PublicAllocatorContract(_ADDRESS).flow_caps, {"vault": _ADDRESS}, 36),
)


def test_rejects_double_prefix() -> None:
    with pytest.raises(ValueError, match="invalid Morpho market ID"):
        parse_morpho_market_id("0x0X" + "ab" * 32)


@pytest.mark.parametrize(("method", "kwargs", "offset"), _METHODS)
@given(raw=st.binary(min_size=32, max_size=32))
@example(raw=bytes(32))
@example(raw=b"\xff" * 32)
def test_morpho_market_id_encoding(method, kwargs, offset: int, raw: bytes) -> None:
    digits = raw.hex()
    for value in (digits, "0x" + digits, "0X" + digits.upper()):
        market_id = MorphoBlueMarketId(value)
        assert parse_morpho_market_id(value) == parse_morpho_market_id(raw)
        assert method(market_id=market_id, **kwargs).data[offset : offset + 32] == raw


@pytest.mark.parametrize(("method", "kwargs"), [(m, k) for m, k, _ in _METHODS])
@given(raw=st.binary(min_size=32, max_size=32))
@example(raw=bytes(32))
def test_morpho_market_id_rejects_malformed_input(method, kwargs, raw: bytes) -> None:
    digits = raw.hex()
    for value in (
        "0x12",
        "",
        digits[:-2],
        digits[:-1],
        digits + "00",
        "0x0X" + digits,
        digits[:2] + " " + digits[2:],
        "g" + digits[1:],
    ):
        with pytest.raises(ValueError, match="invalid Morpho market ID"):
            method(market_id=MorphoBlueMarketId(value), **kwargs)
