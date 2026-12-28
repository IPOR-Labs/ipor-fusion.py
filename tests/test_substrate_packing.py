"""Independent integer packing from the cited Solidity substrate libraries."""

import pytest
from _substrate_packing import _address, _raw, _uint
from hypothesis import example, given

from ipor_fusion.substrates import SubstrateInfo, decode_substrate
from ipor_fusion.types import MarketId


@pytest.mark.parametrize("market", [12, 42, 43, 1202])
@example(value=0)
@example(value=(1 << 248) - 1)
@given(value=_uint(248))
def test_type248_full_tag_and_payload(market: int, value: int) -> None:
    # Odos, Velora and UniversalTokenSwapperSubstrateLib: tag<<248 | payload.
    labels = ("Unknown", "Token", "Target", "Slippage")
    if market in (42, 43):
        labels = ("Unknown", "Token", "Slippage")
    for tag in range(256):
        raw = _raw((tag << 248) | value)
        selector = (tag << 24) | (value >> 224)
        middle = (value >> 160) % (1 << 64)
        if market in (12, 1202) and middle == 0 and selector % (1 << 24) + tag // 4:
            # The other layout of these markets: selector<<224 | target.
            assert decode_substrate(raw, MarketId(market)) == SubstrateInfo(
                address=_address(value % (1 << 160)),
                type_label="Target",
                extra={"selector": f"0x{selector:08x}"},
            )
            continue
        padding = value >> 160
        if market in (12, 1202) and tag == 0 and padding == 0:
            assert decode_substrate(raw, MarketId(market)) == SubstrateInfo(
                address=_address(value % (1 << 160))
            )
            continue
        if tag >= len(labels) or (
            padding
            and (
                (market == 42 and labels[tag] != "Slippage")
                or (market in (12, 1202) and tag == 0)
            )
        ):
            assert decode_substrate(raw, MarketId(market)) == SubstrateInfo(
                raw_hex=raw, type_label="noncanonical", is_error=True
            )
            continue
        label = labels[tag]
        expected = (
            SubstrateInfo(raw_hex=raw, type_label=label, extra={"slippage": str(value)})
            if label == "Slippage"
            else SubstrateInfo(address=_address(value % (1 << 160)), type_label=label)
        )
        assert decode_substrate(raw, MarketId(market)) == expected


@example(address=0, account=0, flags=0)
@example(address=(1 << 160) - 1, account=255, flags=255)
@given(address=_uint(160), account=_uint(8), flags=_uint(8))
def test_dolomite_fields_match_packed_word(
    address: int, account: int, flags: int
) -> None:
    # DolomiteFuseLib.canSupply / canBorrow compare the word built by
    # substrateToBytes32, whose borrow byte is 0 or 1.
    raw = _raw((address << 96) | (account << 88) | (flags << 80))
    expected = SubstrateInfo(raw_hex=raw, type_label="noncanonical", is_error=True)
    if flags < 2:
        expected = SubstrateInfo(
            address=_address(address),
            type_label="DOLOMITE_ASSET",
            extra={"sub_account_id": str(account), "can_borrow": str(flags == 1)},
        )
    assert decode_substrate(raw, MarketId(47)) == expected


@example(address=0, collateral=0, borrow=0, account=0, low=0)
@example(
    address=(1 << 160) - 1,
    collateral=255,
    borrow=255,
    account=255,
    low=((1 << 72) - 1) & ~(1 << 64),
)
@given(
    address=_uint(160),
    collateral=_uint(8),
    borrow=_uint(8),
    account=_uint(8),
    low=_uint(72).map(lambda v: v & ~(1 << 64)),
)
def test_euler_flags_match_solidity_masks(
    address: int, collateral: int, borrow: int, account: int, low: int
) -> None:
    # EulerFuseLib.bytes32ToSubstrate: both boolean bytes are masked with 1.
    # With bit 64 clear the word is an eVault entry, whatever bits 0-71 hold.
    raw = _raw(
        (address << 96) | (collateral << 88) | (borrow << 80) | (account << 72) | low
    )
    assert decode_substrate(raw, MarketId(11)) == SubstrateInfo(
        address=_address(address),
        type_label="EULER_VAULT",
        extra={
            "is_collateral": str(collateral % 2 == 1),
            "can_borrow": str(borrow % 2 == 1),
            "sub_account": f"0x{account:02x}",
        },
    )


@example(pool=0, flags=0, account=0, kind=1, padding=0)
@example(pool=(1 << 160) - 1, flags=(1 << 16) - 1, account=255, kind=255, padding=0)
@given(
    pool=_uint(160),
    flags=_uint(16),
    account=_uint(8),
    kind=_uint(8).map(lambda k: k | 1),
    padding=_uint(64),
)
def test_euler_swap_pool_reads_only_the_kind_bit(
    pool: int, flags: int, account: int, kind: int, padding: int
) -> None:
    # EulerFuseLib.isSwapPoolSubstrate tests bit 64 alone; the flag bytes,
    # the other kind bits and the padding are ignored.
    raw = _raw((pool << 96) | (flags << 80) | (account << 72) | (kind << 64) | padding)
    assert decode_substrate(raw, MarketId(11)) == SubstrateInfo(
        address=_address(pool),
        type_label="EULER_SWAP_POOL",
        extra={"sub_account": f"0x{account:02x}"},
    )


@example(address=0, amount=0, selector=0, slippage=0)
@example(
    address=(1 << 160) - 1,
    amount=(1 << 88) - 1,
    selector=(1 << 32) - 1,
    slippage=(1 << 248) - 1,
)
@given(address=_uint(160), amount=_uint(88), selector=_uint(32), slippage=_uint(248))
def test_async_action_full_tag_and_payload(
    address: int, amount: int, selector: int, slippage: int
) -> None:
    # AsyncActionFuseLib: asset<<88|amount; target<<32|selector; uint248 slippage.
    payloads = {0: (address << 88) | amount, 1: (address << 32) | selector}
    variants = {
        0: SubstrateInfo(
            address=_address(address),
            type_label="ALLOWED_AMOUNT_TO_OUTSIDE",
            extra={"amount": str(amount)},
        ),
        1: SubstrateInfo(
            address=_address(address),
            type_label="ALLOWED_TARGETS",
            extra={"selector": f"0x{selector:08x}"},
        ),
        2: SubstrateInfo(
            raw_hex=_raw((2 << 248) | slippage),
            type_label="ALLOWED_EXIT_SLIPPAGE",
            extra={"slippage": str(slippage)},
        ),
    }
    for tag in range(256):
        raw = _raw((tag << 248) | payloads.get(tag, slippage))
        expected = variants.get(
            tag, SubstrateInfo(raw_hex=raw, type_label=f"type={tag}", is_error=True)
        )
        assert decode_substrate(raw, MarketId(40)) == expected


@example(address=0, selector=0, value=0)
@example(address=(1 << 160) - 1, selector=(1 << 32) - 1, value=(1 << 248) - 1)
@given(address=_uint(160), selector=_uint(32), value=_uint(248))
def test_external_state_full_tag_and_payload(
    address: int, selector: int, value: int
) -> None:
    # ExternalStateSubstrateLib: target selector is ABOVE the address.
    addresses = {1: "ASSET", 3: "CUSTODIAN", 4: "BALANCE_ACCOUNT"}
    scalars = {
        5: ("STALENESS_MAX", "seconds"),
        6: ("BIG_CHANGE_BPS", "bps"),
        7: ("DUST_THRESHOLD", "percent"),
        8: ("MIN_UPDATE_INTERVAL", "seconds"),
    }
    for tag in range(256):
        payload = address if tag in addresses else value
        if tag == 2:
            payload = (selector << 160) | address
        raw = _raw((tag << 248) | payload)
        expected = SubstrateInfo(
            raw_hex=raw,
            type_label="UNDEFINED" if tag == 0 else f"type={tag}",
            is_error=tag > 8,
        )
        if tag in addresses:
            expected = SubstrateInfo(
                address=_address(address), type_label=addresses[tag]
            )
        elif tag == 2:
            expected = SubstrateInfo(
                address=_address(address),
                type_label="TARGET",
                extra={"selector": f"0x{selector:08x}"},
            )
        elif tag in scalars:
            label, unit = scalars[tag]
            expected = SubstrateInfo(
                raw_hex=raw, type_label=label, extra={unit: str(value)}
            )
        assert decode_substrate(raw, MarketId(50)) == expected


@example(address=0, chain=0)
@example(address=(1 << 160) - 1, chain=(1 << 88) - 1)
@given(address=_uint(160), chain=_uint(88))
def test_crosschain_full_tag_and_chain_slot(address: int, chain: int) -> None:
    # CrosschainSubstrateLib: type<<248 | uint88 chainId<<160 | address.
    for tag in range(256):
        raw = _raw((tag << 248) | (chain << 160) | address)
        label = {0: "UNDEFINED", 1: "EXECUTOR", 2: "REMOTE_VAULT"}.get(
            tag, f"type={tag}"
        )
        expected = SubstrateInfo(raw_hex=raw, type_label=label, is_error=tag > 2)
        if tag in (1, 2):
            invalid = (tag == 1 and chain != 0) or (tag == 2 and chain == 0)
            expected = (
                SubstrateInfo(
                    raw_hex=raw,
                    type_label=label,
                    is_error=True,
                    extra={"chain_id": str(chain)},
                )
                if invalid
                else SubstrateInfo(
                    address=_address(address),
                    type_label=label,
                    extra={"chain_id": str(chain)} if tag == 2 else {},
                )
            )
        assert decode_substrate(raw, MarketId(54)) == expected
