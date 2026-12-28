"""The text of a vault's balance diff, over hand-built diffs."""

from __future__ import annotations

from dataclasses import replace

import pytest
from _vault_diff import DIFF, OTHER, TX, VAULT, change

from ipor_fusion import (
    IporFusionMarkets,
    TransactionBalanceDiff,
    VaultBalanceDiff,
    build_vault_diff_json,
)
from ipor_fusion.cli.vault_diff_view import _print_vault_diff
from ipor_fusion.types import Decimals, parse_tx_hash

THIRD = parse_tx_hash(b"\xbb" * 32)

RANGE_TEXT = f"""\
Vault:        {VAULT}
Chain:        base (chain-id=8453)
Before:       end of block 1000 (2023-11-14T22:13:20Z)
After:        end of block 1005 (2023-11-14T22:13:30Z)

Balance Changes (USDC):
  Balance              Before  After  Change
  -------------------  ------  -----  ------
  MORPHO (14)          0.0     2.5    +2.5
  Underlying on vault  4.0     1.5    -2.5
  Rewards manager      0.3     0.1    -0.2
  totalAssets          11.0    11.0   0.0
  Markets with no change, not shown: 1

  Market balances are the ones the vault stores: a market that was not
  refreshed shows no change, whatever its position earned. The changes
  need not add up to the change of totalAssets.
"""


def _text(
    capsys: pytest.CaptureFixture[str],
    diff: VaultBalanceDiff | TransactionBalanceDiff,
) -> str:
    _print_vault_diff(build_vault_diff_json(diff, "base"))
    # Without the padding of the table's last column.
    lines = capsys.readouterr().out.splitlines()
    return "".join(f"{line.rstrip()}\n" for line in lines)


def _row(text: str, label: str) -> list[str]:
    (line,) = (li for li in text.splitlines() if li.startswith(f"  {label}  "))
    return line.removeprefix(f"  {label}").split()


def test_the_text_of_a_block_range(capsys: pytest.CaptureFixture[str]):
    assert _text(capsys, DIFF) == RANGE_TEXT


def test_a_market_changed_by_less_than_the_decimals_shown_is_listed(
    capsys: pytest.CaptureFixture[str],
):
    diff = replace(
        DIFF,
        asset_decimals=Decimals(18),
        markets={IporFusionMarkets.MORPHO: change(0, 1)},
    )
    text = _text(capsys, diff)
    assert _row(text, "MORPHO (14)") == ["0.0", "0.0", "+<0.000001"]
    # Every market changed, so there is no count of unchanged ones.
    assert "not shown" not in text


def test_a_transaction_names_the_others_mixed_into_its_block(
    capsys: pytest.CaptureFixture[str],
):
    text = _text(
        capsys, TransactionBalanceDiff(tx_hash=TX, diff=DIFF, other_transactions=())
    )
    assert f"Transaction:  {TX}\n" in text
    assert text.endswith(
        "No other transaction with an event\nof the vault was seen in it.\n"
    )

    text = _text(
        capsys,
        TransactionBalanceDiff(
            tx_hash=TX, diff=DIFF, other_transactions=(OTHER, THIRD)
        ),
    )
    assert text.endswith(f"an event of the vault (2):\n  {OTHER}\n  {THIRD}\n")


def test_unreadable_rewards_are_not_shown_as_zero(capsys: pytest.CaptureFixture[str]):
    text = _text(capsys, replace(DIFF, rewards_manager_balance=None))
    assert _row(text, "Rewards manager") == ["unknown"] * 3


def test_a_block_time_past_year_9999_is_named(capsys: pytest.CaptureFixture[str]):
    text = _text(capsys, replace(DIFF, to_block_timestamp=253_402_300_800))
    assert "After:        end of block 1005 (after year 9999)\n" in text


@pytest.mark.parametrize(
    ("before", "after", "decimals", "shown"),
    [
        (0, 1_234_567_890, 6, "+1,234.56789"),
        (1_234_567_890, 0, 6, "-1,234.56789"),
        (5, 5, 6, "0.0"),
        # Too small for the six decimals shown, but not "no change".
        (0, 1, 18, "+<0.000001"),
        (1, 0, 18, "-<0.000001"),
        (0, 1_500, 0, "+1,500"),
        (7, 7, 0, "0"),
    ],
)
def test_a_change_carries_its_sign(
    capsys: pytest.CaptureFixture[str],
    before: int,
    after: int,
    decimals: int,
    shown: str,
):
    diff = replace(
        DIFF, asset_decimals=Decimals(decimals), total_assets=change(before, after)
    )
    assert _row(_text(capsys, diff), "totalAssets")[-1] == shown
