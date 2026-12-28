"""Words granted on deployed vaults, where one market id carries several layouts.

The words are public chain state; the comment on each group names the contract
that reads them.
"""

import pytest
from eth_utils import to_checksum_address
from hypothesis import example, given
from hypothesis import strategies as st

from ipor_fusion import (
    SubstrateInfo,
    UniversalTokenSwapperSubstrates,
    decode_substrate,
)
from ipor_fusion.types import MarketId, parse_hex_address

SWAPPERS = (12, 1202)
TAGGED_AT_160 = {
    29: ("", "ZAPPER", "REGISTRY"),
    30: ("UNDEFINED", "Gauge", "Pool"),
    33: ("UNDEFINED", "Gauge", "Pool"),
}


@pytest.mark.parametrize("market", SWAPPERS)
@pytest.mark.parametrize(
    ("word", "selector", "target"),
    [
        # UniversalTokenSwapperWithVerificationFuse.toBytes32, Arbitrum vault
        # 0x0047a8cf602c30b908dd720cb165816deef93b1c
        (
            "0x095ea7b30000000000000000af88d065e77c8cc2239327c5edb3a432268e5831",
            "0x095ea7b3",
            "0xaf88d065e77c8cc2239327c5edb3a432268e5831",
        ),
        (
            "0x801e6da30000000000000000835b6725e6f017803d68a0ab78fdaaa6495c60bc",
            "0x801e6da3",
            "0x835b6725e6f017803d68a0ab78fdaaa6495c60bc",
        ),
        # Synthetic: the first byte of the selector is also a tag of
        # UniversalTokenSwapperSubstrateLib (Target, then Slippage).
        (
            "0x022c0d9f0000000000000000835b6725e6f017803d68a0ab78fdaaa6495c60bc",
            "0x022c0d9f",
            "0x835b6725e6f017803d68a0ab78fdaaa6495c60bc",
        ),
        (
            "0x03a1b2c30000000000000000835b6725e6f017803d68a0ab78fdaaa6495c60bc",
            "0x03a1b2c3",
            "0x835b6725e6f017803d68a0ab78fdaaa6495c60bc",
        ),
    ],
)
def test_swapper_selector_words(
    market: int, word: str, selector: str, target: str
) -> None:
    assert decode_substrate(word, MarketId(market)) == SubstrateInfo(
        address=parse_hex_address(target),
        type_label="Target",
        extra={"selector": selector},
    )


@pytest.mark.parametrize("market", SWAPPERS)
@example(selector=0x04000000, target=0)
@example(selector=0xFFFFFFFF, target=(1 << 160) - 1)
@given(
    selector=st.integers(1, (1 << 32) - 1).filter(
        lambda s: s not in (0x01000000, 0x02000000, 0x03000000)
    ),
    target=st.integers(0, (1 << 160) - 1),
)
def test_every_swapper_selector_word_keeps_both_fields(
    market: int, selector: int, target: int
) -> None:
    raw = ((selector << 224) | target).to_bytes(32, "big")
    info = decode_substrate(raw, MarketId(market))
    assert not info.is_error
    assert info.extra == {"selector": f"0x{selector:08x}"}
    assert info.address is not None
    assert int(info.address, 16) == target


@pytest.mark.parametrize("market", SWAPPERS)
@example(value=1, wad=0)
@example(value=(1 << 160) - 1, wad=10**18)
@given(value=st.integers(1, (1 << 160) - 1), wad=st.integers(0, 10**18))
def test_encoded_typed_words_are_never_read_as_selectors(
    market: int, value: int, wad: int
) -> None:
    address = to_checksum_address(f"0x{value:040x}")
    encode = UniversalTokenSwapperSubstrates
    for word, label in (
        (encode.token(address), "Token"),
        (encode.target(address), "Target"),
    ):
        assert decode_substrate(word, MarketId(market)) == SubstrateInfo(
            address=parse_hex_address(address), type_label=label
        )
    slippage = decode_substrate(encode.slippage(wad), MarketId(market))
    assert slippage.type_label == "Slippage"
    assert slippage.extra == {"slippage": str(wad)}


@pytest.mark.parametrize("market", SWAPPERS)
def test_enso_words_on_a_swapper_market_stay_errors(market: int) -> None:
    # Granted on market 12 of an Ethereum vault whose swapper cannot match them.
    word = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc22e1a7d4d0100000000000000"
    assert decode_substrate(word, MarketId(market)) == SubstrateInfo(
        raw_hex=word, type_label="noncanonical", is_error=True
    )


def test_morpho_rewards_grants_the_distributor_address() -> None:
    # MorphoClaimFuse checks isSubstrateAsAssetGranted(universalRewardsDistributor).
    distributor = "b8fef900b383db2dbbf4458c7f46acf5b140f26d"
    assert decode_substrate("0x" + "00" * 12 + distributor, MarketId(22)) == (
        SubstrateInfo(address=parse_hex_address("0x" + distributor))
    )
    dirty = decode_substrate("0x" + "11" * 12 + distributor, MarketId(22))
    assert dirty.is_error
    assert dirty.address is None


@pytest.mark.parametrize(
    "word",
    [
        # TacValidatorAddressConverter: a length byte and the first 31
        # characters of a validator address, then the rest of it.
        "0x3174616376616c6f70657231326634377139746467726d63376164756c716761",
        "0x7030756878756b666c686867327078786e770000000000000000000000000000",
    ],
)
def test_tac_validator_words_carry_no_address(word: str) -> None:
    assert decode_substrate(word, MarketId(28)) == SubstrateInfo(
        raw_hex=word, type_label="TAC_VALIDATOR_WORD"
    )


@pytest.mark.parametrize("market", TAGGED_AT_160)
@example(address=0)
@example(address=(1 << 160) - 1)
@example(address=0x75036B1D6DE5665C60F5C33BB4A64E8E123211A2)
@given(address=st.integers(0, (1 << 160) - 1))
def test_markets_tagged_above_the_address(market: int, address: int) -> None:
    # 29: a Liquity registry is a plain address; the Ebisu fuses deployed with
    # this market id read EbisuZapperSubstrateLib words. 30, 33: AreodromeLib,
    # AreodromeSlipstreamLib.
    labels = TAGGED_AT_160[market]
    for tag in range(256):
        raw = ((tag << 160) | address).to_bytes(32, "big")
        info = decode_substrate(raw, MarketId(market))
        if tag < len(labels):
            assert info == SubstrateInfo(
                address=parse_hex_address(f"0x{address:040x}"), type_label=labels[tag]
            )
        else:
            assert info.is_error
            assert info.address is None
    for bit in range(168, 256):
        raw = ((1 << bit) | (1 << 160) | address).to_bytes(32, "big")
        info = decode_substrate(raw, MarketId(market))
        assert info.is_error
        assert info.address is None
