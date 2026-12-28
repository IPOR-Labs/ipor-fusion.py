"""`build_vault_diff_json` over hand-built diffs."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from eth_utils import to_checksum_address

from ipor_fusion import (
    BalanceChange,
    IporFusionMarkets,
    TransactionBalanceDiff,
    VaultBalanceDiff,
    build_vault_diff_json,
)
from ipor_fusion.mcp.models import VaultDiffResponse
from ipor_fusion.types import (
    Amount,
    ChainId,
    Decimals,
    MarketId,
    Timestamp,
    parse_plasma_vault_address,
    parse_tx_hash,
)

VAULT = parse_plasma_vault_address(to_checksum_address("0x" + "7a" * 20))
ASSET = to_checksum_address("0x" + "5d" * 20)
TX, OTHER = (parse_tx_hash(bytes([n]) * 32) for n in (0xAA, 0xEE))
UNNAMED_MARKET = MarketId(987_654)


def _change(before: int, after: int) -> BalanceChange:
    return BalanceChange(Amount(before), Amount(after))


DIFF = VaultBalanceDiff(
    vault=VAULT,
    chain_id=ChainId(8453),
    from_block=1_000,
    to_block=1_005,
    from_block_timestamp=Timestamp(1_700_000_000),
    to_block_timestamp=Timestamp(1_700_000_010),
    asset=ASSET,
    asset_symbol="USDC",
    asset_decimals=Decimals(6),
    markets={
        IporFusionMarkets.MORPHO: _change(0, 2_500_000),
        IporFusionMarkets.AAVE_V3: _change(7_000_000, 7_000_000),
    },
    underlying_balance_on_vault=_change(4_000_000, 1_500_000),
    rewards_manager_balance=_change(300_000, 100_000),
    total_assets=_change(11_000_000, 11_000_000),
)


def test_the_document_of_a_block_range():
    zero = {"raw": 0, "formatted": "0.0"}
    seven = {"raw": 7_000_000, "formatted": "7.0"}
    eleven = {"raw": 11_000_000, "formatted": "11.0"}
    document = build_vault_diff_json(DIFF, "base")
    assert document == {
        "vault": VAULT,
        "chain": "base",
        "chain_id": 8453,
        "before": {
            "block": 1_000,
            "block_timestamp": 1_700_000_000,
            "block_timestamp_utc": "2023-11-14T22:13:20Z",
        },
        "after": {
            "block": 1_005,
            "block_timestamp": 1_700_000_010,
            "block_timestamp_utc": "2023-11-14T22:13:30Z",
        },
        "transaction": None,
        "asset": {"address": ASSET, "symbol": "USDC", "decimals": 6},
        "total_assets": {"before": eleven, "after": eleven, "delta": zero},
        "underlying_balance_on_vault": {
            "before": {"raw": 4_000_000, "formatted": "4.0"},
            "after": {"raw": 1_500_000, "formatted": "1.5"},
            "delta": {"raw": -2_500_000, "formatted": "-2.5"},
        },
        "rewards_manager_balance": {
            "before": {"raw": 300_000, "formatted": "0.3"},
            "after": {"raw": 100_000, "formatted": "0.1"},
            "delta": {"raw": -200_000, "formatted": "-0.2"},
        },
        "markets": [
            {
                "market": "MORPHO",
                "market_id": 14,
                "before": zero,
                "after": {"raw": 2_500_000, "formatted": "2.5"},
                "delta": {"raw": 2_500_000, "formatted": "2.5"},
            },
            {
                "market": "AAVE_V3",
                "market_id": 1,
                "before": seven,
                "after": seven,
                "delta": zero,
            },
        ],
    }
    assert json.loads(json.dumps(document)) == document


def test_a_transaction_changes_only_the_transaction_key():
    result = TransactionBalanceDiff(tx_hash=TX, diff=DIFF, other_transactions=(OTHER,))
    document = build_vault_diff_json(result, "base")
    assert document["transaction"] == {"hash": TX, "other_transactions": [OTHER]}
    assert {**document, "transaction": None} == build_vault_diff_json(DIFF, "base")


@pytest.mark.parametrize(
    "result",
    [
        TransactionBalanceDiff(tx_hash=TX, diff=DIFF, other_transactions=(OTHER,)),
        replace(DIFF, rewards_manager_balance=None),
    ],
    ids=["transaction", "range-without-rewards"],
)
def test_the_mcp_model_dumps_the_document_verbatim(
    result: VaultBalanceDiff | TransactionBalanceDiff,
):
    document = build_vault_diff_json(result, "base")
    dumped = VaultDiffResponse.model_validate(document).model_dump(mode="json")
    # As text, so that the order of the keys counts too.
    assert json.dumps(dumped) == json.dumps(document)


def test_the_mcp_model_takes_a_block_time_past_year_9999():
    document = build_vault_diff_json(
        replace(DIFF, to_block_timestamp=253_402_300_800), "base"
    )
    dumped = VaultDiffResponse.model_validate(document).model_dump(mode="json")
    assert dumped["after"] == document["after"]


def test_unreadable_rewards_are_null():
    diff = replace(DIFF, rewards_manager_balance=None)
    assert build_vault_diff_json(diff, "base")["rewards_manager_balance"] is None


def test_a_market_without_a_name_is_labeled_by_its_id():
    diff = replace(DIFF, markets={UNNAMED_MARKET: _change(0, 0)})
    (market,) = build_vault_diff_json(diff, "base")["markets"]
    assert (market["market"], market["market_id"]) == ("987654", UNNAMED_MARKET)


def test_a_block_time_past_year_9999_has_no_utc_text():
    diff = replace(DIFF, to_block_timestamp=253_402_300_800)
    assert build_vault_diff_json(diff, "base")["after"] == {
        "block": 1_005,
        "block_timestamp": 253_402_300_800,
        "block_timestamp_utc": None,
    }


@pytest.mark.parametrize(
    ("fall", "decimals", "formatted"),
    [
        (1, 6, "-0.000001"),
        (1_234_567_890, 6, "-1,234.56789"),
        (3 * 10**18, 18, "-3.0"),
        # Below the six decimals shown, only the sign tells that it fell.
        (1, 18, "-0.0"),
        (1_500, 0, "-1,500"),
    ],
)
def test_a_fall_is_formatted_as_its_size_with_a_minus(
    fall: int, decimals: int, formatted: str
):
    diff = replace(
        DIFF, asset_decimals=Decimals(decimals), total_assets=_change(fall, 0)
    )
    delta = build_vault_diff_json(diff, "base")["total_assets"]["delta"]
    assert delta == {"raw": -fall, "formatted": formatted}
