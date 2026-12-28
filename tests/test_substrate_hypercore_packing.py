"""HyperCoreSubstrateLib packing agreement at every declared field width."""

from _substrate_packing import _address, _raw, _uint
from hypothesis import example, given

from ipor_fusion.substrates import SubstrateInfo, decode_substrate
from ipor_fusion.types import MarketId


def _invalid(raw: str, label: str) -> SubstrateInfo:
    return SubstrateInfo(
        raw_hex=raw,
        type_label=label,
        is_error=True,
        extra={"error": "invalid HyperCore substrate"},
    )


@example(address=0, value=0)
@example(address=(1 << 160) - 1, value=(1 << 64) - 1)
@given(address=_uint(160), value=_uint(64))
def test_hypercore_address_fields(address: int, value: int) -> None:
    for tag, label, extra in (
        (1, "SPOT_TOKEN", {"token_index": str(value)}),
        (3, "DESTINATION", {}),
        (4, "BUILDER", {"max_fee_rate_decibps": str(value)}),
    ):
        payload = address if tag == 3 else (value << 160) | address
        raw = _raw((tag << 248) | payload)
        assert decode_substrate(raw, MarketId(55)) == SubstrateInfo(
            address=_address(address), type_label=label, extra=extra
        )


@example(asset=0, cap=0)
@example(asset=(1 << 32) - 1, cap=(1 << 88) - 1)
@example(asset=9999, cap=1)
@example(asset=10000, cap=1)
@example(asset=109999, cap=1)
@example(asset=110000, cap=1)
@example(asset=99999999, cap=1)
@example(asset=100000000, cap=1)
@given(asset=_uint(32), cap=_uint(88))
def test_hypercore_perp_fields_and_every_reduce_flag(asset: int, cap: int) -> None:
    # Asset families use HyperCoreLib's numeric ranges, not the SDK helpers.
    extra = {"asset": str(asset), "max_notional_usd6": str(cap)}
    if asset < 10000:
        extra.update(dex="0", read_index=str(asset))
    elif 110000 <= asset < 100000000:
        extra.update(dex=str((asset - 100000) // 10000), read_index=str(asset - 100000))
    for flag in range(256):
        raw = _raw((2 << 248) | (asset << 216) | (cap << 128) | (flag << 120))
        expected = _invalid(raw, "PERP_MARKET")
        if flag in (0, 1):
            expected = SubstrateInfo(
                raw_hex=raw,
                type_label="PERP_MARKET",
                extra={**extra, "reduce_only_required": str(flag == 1).lower()},
            )
        assert decode_substrate(raw, MarketId(55)) == expected
    raw = _raw((7 << 248) | (asset << 216) | (cap << 128))
    assert decode_substrate(raw, MarketId(55)) == SubstrateInfo(
        raw_hex=raw,
        type_label="PERP_POSITION_CAP",
        extra={"asset": str(asset), "max_position_notional_usd6": str(cap)},
    )


@example(index=0, cap=0)
@example(index=(1 << 64) - 1, cap=(1 << 128) - 1)
@given(index=_uint(64), cap=_uint(128))
def test_hypercore_send_cap_matches_packed_fields(index: int, cap: int) -> None:
    raw = _raw((6 << 248) | (index << 128) | cap)
    assert decode_substrate(raw, MarketId(55)) == SubstrateInfo(
        raw_hex=raw,
        type_label="SEND_CAP",
        extra={"token_index": str(index), "max_wei": str(cap)},
    )


@example(value=0)
@example(value=(1 << 240) - 1)
@given(value=_uint(240))
def test_hypercore_config_all_keys_and_uint240_value(value: int) -> None:
    names = (
        "WindowTransferSeconds",
        "WindowOrderSeconds",
        "MaxUsdClassTransferUsd6",
        "PerpDexIds",
        "SettlementMode",
        "SpotSendBridgeEnabled",
        "TransferTimeoutSeconds",
        "ActivationFeeAllowanceUsdcWei",
        "MaxNavJumpBps",
        "MaxMarkOracleDeviationBps",
        "NavJumpFloorUsd6",
        "NavZeroBaselineCapUsd6",
    )
    for key in range(256):
        raw = _raw((5 << 248) | (key << 240) | value)
        expected = _invalid(raw, f"CONFIG key={key}")
        if 1 <= key <= len(names):
            extra = {"key": names[key - 1], "value": str(value)}
            if key in (2, 5):
                extra["reserved"] = "true"
            expected = SubstrateInfo(raw_hex=raw, type_label="CONFIG", extra=extra)
        assert decode_substrate(raw, MarketId(55)) == expected


@example(value=0)
@example(value=(1 << 248) - 1)
@given(value=_uint(248))
def test_hypercore_every_unknown_tag(value: int) -> None:
    for tag in (0, *range(10, 256)):
        raw = _raw((tag << 248) | value)
        assert decode_substrate(raw, MarketId(55)) == _invalid(raw, f"type={tag}")


@example(index=0, notional=0, deviation=0, window=0)
@example(
    index=(1 << 32) - 1,
    notional=(1 << 88) - 1,
    deviation=(1 << 16) - 1,
    window=(1 << 32) - 1,
)
@given(index=_uint(32), notional=_uint(88), deviation=_uint(16), window=_uint(32))
def test_hypercore_spot_market_matches_packed_fields(
    index: int, notional: int, deviation: int, window: int
) -> None:
    word = (
        (8 << 248)
        | (index << 216)
        | (notional << 128)
        | (deviation << 112)
        | (window << 80)
    )
    raw = _raw(word)
    assert decode_substrate(raw, MarketId(55)) == SubstrateInfo(
        raw_hex=raw,
        type_label="SPOT_MARKET",
        extra={
            "spot_index": str(index),
            "max_notional_usd6": str(notional),
            "max_deviation_bps": str(deviation),
            "window_seconds": str(window),
        },
    )
    for bit in range(80):
        dirty = _raw(word | (1 << bit))
        assert decode_substrate(dirty, MarketId(55)) == _invalid(dirty, "SPOT_MARKET")


@example(index=0, cap=0)
@example(index=(1 << 64) - 1, cap=(1 << 128) - 1)
@given(index=_uint(64), cap=_uint(128))
def test_hypercore_spot_balance_cap_matches_packed_fields(index: int, cap: int) -> None:
    word = (9 << 248) | (index << 128) | cap
    raw = _raw(word)
    assert decode_substrate(raw, MarketId(55)) == SubstrateInfo(
        raw_hex=raw,
        type_label="SPOT_BALANCE_CAP",
        extra={"token_index": str(index), "cap_usd6": str(cap)},
    )
    for bit in range(192, 248):
        dirty = _raw(word | (1 << bit))
        assert decode_substrate(dirty, MarketId(55)) == _invalid(
            dirty, "SPOT_BALANCE_CAP"
        )


def test_hypercore_spot_words_granted_on_hyperevm() -> None:
    # Granted to 0x41c46c328036fa7865d5cb15d531d7c5120f05c8 on 2026-12-10.
    market = decode_substrate(
        "0x080000006b0000000000000000e4e1c000640000000a00000000000000000000",
        MarketId(55),
    )
    assert not market.is_error
    assert market.extra == {
        "spot_index": "107",
        "max_notional_usd6": "15000000",
        "max_deviation_bps": "100",
        "window_seconds": "10",
    }
    cap = decode_substrate(
        "0x0900000000000000000000000000009600000000000000000000000000e4e1c0",
        MarketId(55),
    )
    assert not cap.is_error
    assert cap.extra == {"token_index": "150", "cap_usd6": "15000000"}
