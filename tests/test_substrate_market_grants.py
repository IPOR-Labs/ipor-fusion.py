"""Substrates of the BNB Chain, reserve vault, Valdora and Lotus markets."""

import pytest
from _substrate_packing import _address, _raw, _uint
from hypothesis import example, given

from ipor_fusion import IporFusionMarkets
from ipor_fusion.substrates import SubstrateInfo, decode_substrate

LISTA = IporFusionMarkets.LISTA_LENDING


@example(address=0)
@example(address=(1 << 160) - 1)
@given(address=_uint(160))
def test_lista_typed_words_name_an_address_only_when_clean(address: int) -> None:
    for tag, label in ((1, "COLLATERAL"), (2, "PROVIDER")):
        word = (tag << 248) | address
        assert decode_substrate(_raw(word), LISTA) == SubstrateInfo(
            address=_address(address), type_label=label
        )
        for bit in range(160, 248):
            raw = _raw(word | (1 << bit))
            assert decode_substrate(raw, LISTA) == SubstrateInfo(
                raw_hex=raw, type_label="LISTA_MARKET_ID"
            )


@example(low=0)
@example(low=(1 << 160) - 1)
@given(low=_uint(160))
def test_lista_reads_every_other_type_byte_as_a_market_id(low: int) -> None:
    for tag in (0, *range(3, 256)):
        raw = _raw((tag << 248) | low)
        assert decode_substrate(raw, LISTA) == SubstrateInfo(
            raw_hex=raw, type_label="LISTA_MARKET_ID"
        )


@pytest.mark.parametrize(
    "market",
    [
        IporFusionMarkets.RESERVE_VAULT,
        IporFusionMarkets.LISTA_LENDING_FLASH_LOAN,
        IporFusionMarkets.VALDORA,
        IporFusionMarkets.LOTUS_ERC4626_WRAP,
        IporFusionMarkets.LOTUS_ERC4626_YIELD,
    ],
)
def test_a_dirty_word_grants_no_address_where_the_fuse_checks_the_whole_word(market):
    address = (1 << 159) | 1
    assert decode_substrate(_raw(address), market) == SubstrateInfo(
        address=_address(address)
    )
    for bit in range(160, 256):
        info = decode_substrate(_raw(address | (1 << bit)), market)
        assert info.is_error
        assert info.address is None


@pytest.mark.parametrize(
    "market", [IporFusionMarkets.RESERVE_VAULT_BOOST, IporFusionMarkets.VENUS_CORE]
)
def test_the_upper_bits_are_dropped_where_the_contract_drops_them(market):
    address = (1 << 159) | 1
    for word in (address, address | (1 << 160), address | (1 << 255)):
        assert decode_substrate(_raw(word), market) == SubstrateInfo(
            address=_address(address)
        )


def test_lotus_words_are_named_but_not_guessed():
    # Granted to 0xdf0d13ada59eaaed36c1348247e3d9ecc06a9355 on Ethereum.
    raw = "0x5c155d1ff205d63ffcb887cfa72f53d91b5c2be276afc173e6bfebed7fe6da2a"
    assert decode_substrate(raw, IporFusionMarkets.LOTUS) == SubstrateInfo(
        raw_hex=raw, type_label="no_decoder(LOTUS)"
    )
