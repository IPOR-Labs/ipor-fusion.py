"""The `hypercore` block of `vault info`: the CLI producer's dict validates
against the MCP model, field by field."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from web3 import Web3

from ipor_fusion.field_docs import DOCS
from ipor_fusion.mcp.models import (
    HyperCorePendingEntry,
    HyperCoreSection,
    VaultInfoResponse,
)
from ipor_fusion.readers.hypercore import (
    HyperCoreActionClass,
    HyperCoreEffectKind,
    HyperCoreNav,
    HyperCorePendingState,
    HyperCorePerpLeg,
    HyperCorePerpMarket,
    HyperCoreSpotLeg,
    HyperCoreVaultState,
)
from ipor_fusion.types import ZERO_ADDRESS, Amount, Decimals, MarketId, Price
from ipor_fusion.vault_info import (
    _build_hypercore_json,
)

USDC = Web3.to_checksum_address("0xb88339cb7199b77e23db6e890353e22632ba630f")
FUSE = Web3.to_checksum_address("0x66f605b579dbe23c552edcf480de71198f3c4cd1")


def _state(*, pending: HyperCorePendingState | None) -> HyperCoreVaultState:
    nav = HyperCoreNav(
        core_user_exists=True,
        perp_dex_bitmap=2,
        spot=(
            HyperCoreSpotLeg(
                0,
                USDC,
                824_500,
                0,
                8,
                Price(USDC, Amount(10**8), Decimals(8)),
                8_245_000_000_000_000,
            ),
        ),
        native_perp=HyperCorePerpLeg(0, 0, 0),
        hip3=(HyperCorePerpLeg(1, -5, -5 * 10**12),),
        perp_price=Price(USDC, Amount(10**8), Decimals(8)),
        value_wad=8_245_000_000_000_000 - 5 * 10**12,
    )
    return HyperCoreVaultState(
        market_id=MarketId(55),
        balance_fuse=FUSE,
        nav=nav,
        balance_fuse_value_wad=nav.value_wad,
        pending=pending,
        perp_markets=(
            HyperCorePerpMarket(110_002, 1, 10_002, "xyz:NVDA", 15_000_000, False),
        ),
    )


PENDING = HyperCorePendingState(
    pending_until=1_790_609_642,
    enqueued_l1_block=1_164_341_828,
    enqueued_evm_block=47_125_670,
    action_class=HyperCoreActionClass.TRANSFER,
    action_id=13,
    payload_hash=b"\x30" * 32,
    cached_value_wad=10**16,
    action_nonce=32,
    effect_kind=HyperCoreEffectKind.NONE,
    effect_token_index=0,
    effect_evm_asset=Web3.to_checksum_address("0x" + "00" * 20),
    timeout_at=0,
    expected_balance=0,
    last_order_l1_block=0,
    effect_rewards_manager=Web3.to_checksum_address("0x" + "00" * 20),
    effect_rewards_update_balance_timestamp=0,
    expected_rewards_raw_sum=0,
    expected_rewards_vested_sum=0,
    effect_rewards_transferred_tokens=0,
    effect_rewards_last_update_balance=0,
    pending=False,
    settled=True,
    current_l1_block=1_168_823_034,
    current_timestamp=1_790_931_001,
    l1_block_available=True,
)

REWARDS_MANAGER = Web3.to_checksum_address("0x" + "5a" * 20)

# A Core -> EVM bridge of the underlying, bound to the rewards manager.
BOUND = replace(
    PENDING,
    effect_kind=HyperCoreEffectKind.EVM_BALANCE,
    effect_evm_asset=USDC,
    expected_balance=1_500_000,
    timeout_at=1_790_613_242,
    effect_rewards_manager=REWARDS_MANAGER,
    effect_rewards_update_balance_timestamp=1_790_600_000,
    expected_rewards_raw_sum=2_000_000,
    expected_rewards_vested_sum=1_900_000,
    effect_rewards_transferred_tokens=300_000,
    effect_rewards_last_update_balance=400_000,
    pending=True,
    settled=False,
)


def test_producer_dict_validates_against_the_model():
    payload = _build_hypercore_json(MagicMock(hypercore=_state(pending=PENDING)))
    assert payload is not None
    section = HyperCoreSection.model_validate(payload)
    assert section.market == "HYPERCORE" and section.market_id == 55
    assert section.nav_wad == 8_245_000_000_000_000 - 5 * 10**12
    assert section.nav_matches_balance_fuse is True
    assert section.spot[0].price_usd == 1.0 and section.spot[0].value_usd == 0.008245
    assert section.hip3[0].account_value_usd6 == -5
    assert section.perp_markets[0].coin == "xyz:NVDA"
    assert section.pending is not None
    assert section.pending.action_class == "TRANSFER"
    assert section.pending.effect_kind == "NONE"
    assert section.pending.pending_until_utc == "2026-09-28T15:34:02Z"


def test_rewards_binding_reaches_the_model():
    payload = _build_hypercore_json(MagicMock(hypercore=_state(pending=BOUND)))
    assert payload is not None
    pending = HyperCoreSection.model_validate(payload).pending
    assert pending is not None
    assert pending.effect_rewards_manager == REWARDS_MANAGER
    assert pending.effect_rewards_update_balance_timestamp == 1_790_600_000
    assert (pending.expected_rewards_raw_sum, pending.expected_rewards_vested_sum) == (
        2_000_000,
        1_900_000,
    )
    assert (
        pending.effect_rewards_transferred_tokens,
        pending.effect_rewards_last_update_balance,
    ) == (300_000, 400_000)


def test_a_pending_block_without_the_rewards_keys_validates():
    payload = _build_hypercore_json(MagicMock(hypercore=_state(pending=PENDING)))
    assert payload is not None and payload["pending"] is not None
    older = {
        key: value
        for key, value in payload["pending"].items()
        if not key.startswith(("effect_rewards_", "expected_rewards_"))
    }
    assert len(older) == len(payload["pending"]) - 6
    pending = HyperCorePendingEntry.model_validate(older)
    assert pending.effect_rewards_manager == ZERO_ADDRESS
    assert (
        pending.effect_rewards_update_balance_timestamp,
        pending.expected_rewards_raw_sum,
        pending.expected_rewards_vested_sum,
        pending.effect_rewards_transferred_tokens,
        pending.effect_rewards_last_update_balance,
    ) == (0, 0, 0, 0, 0)


def test_the_perp_price_reaches_the_model():
    payload = _build_hypercore_json(MagicMock(hypercore=_state(pending=None)))
    assert payload is not None
    section = HyperCoreSection.model_validate(payload)
    assert section.perp_price_usd == 1.0
    assert section.hip3[0].value_usd == -0.000005


def test_an_unpriced_perp_keeps_its_account_value():
    state = _state(pending=None)
    nav = replace(
        state.nav,
        spot=(),
        native_perp=HyperCorePerpLeg(0, 7_000_000, 0),
        hip3=(),
        perp_price=None,
        value_wad=0,
    )
    payload = _build_hypercore_json(MagicMock(hypercore=replace(state, nav=nav)))
    assert payload is not None
    section = HyperCoreSection.model_validate(payload)
    assert section.perp_price_usd is None
    assert section.native_perp is not None
    assert (section.native_perp.account_value_usd6, section.native_perp.value_usd) == (
        7_000_000,
        0.0,
    )


def test_a_block_without_the_perp_price_keys_validates():
    payload = _build_hypercore_json(MagicMock(hypercore=_state(pending=None)))
    assert payload is not None
    older = {
        key: value
        for key, value in payload.items()
        if key not in {"perp_price_usd", "perp_price_usd_note"}
    }
    section = HyperCoreSection.model_validate(older)
    assert section.perp_price_usd is None
    assert section.perp_price_usd_note == DOCS["hypercore"]["perp_price_usd"]


def test_unknown_pending_reader_and_absent_market_are_null():
    payload = _build_hypercore_json(MagicMock(hypercore=_state(pending=None)))
    assert payload is not None and payload["pending"] is None
    HyperCoreSection.model_validate(payload)
    assert _build_hypercore_json(MagicMock(hypercore=None)) is None
    assert "hypercore" in VaultInfoResponse.model_fields


@pytest.mark.parametrize(
    "unknown",
    [
        {"action_class": HyperCoreActionClass(9)},
        {"effect_kind": HyperCoreEffectKind(9)},
    ],
    ids=["action_class", "effect_kind"],
)
def test_an_unknown_pending_enum_leaves_the_pending_block_null(unknown):
    pending = replace(PENDING, pending=True, settled=False, **unknown)
    payload = _build_hypercore_json(MagicMock(hypercore=_state(pending=pending)))
    assert payload is not None and payload["pending"] is None
    HyperCoreSection.model_validate(payload)
