"""Validation behavior the example tests left open: USD valuation at a price
other than 1, the Fuse Whitelist wired through `validate_vault`, and the exact
thresholds of the pending-withdrawal and market-storage-drift diagnostics."""

from __future__ import annotations

from dataclasses import dataclass, field
from unittest.mock import MagicMock, patch

import pytest
from _validation import validate
from eth_utils import to_checksum_address
from test_validation import AAVE, FUSE, MORPHO, VAULT, Queue, State

from ipor_fusion import (
    BalanceFuse,
    LendingMarketHealth,
    UnreadableLendingMarket,
    VaultLendingHealth,
    validate_vault,
)
from ipor_fusion.errors import AddressRegistryError
from ipor_fusion.fuse_whitelist import (
    FuseState,
    FuseWhitelist,
    FuseWhitelistCheck,
    WhitelistEntry,
)
from ipor_fusion.types import FuseAddress, MarketId

UNIT = 10**6  # asset_decimals=6 below


def _usdc(**overrides: object) -> State:
    return State(asset_decimals=6, **overrides)


def _checks(state: State, balance: int) -> list[tuple[str, str]]:
    return [(f.check, f.severity) for f in validate(state, balance).findings]


class TestUsdValuation:
    """At a price of 2 every USD field is twice its asset amount; a price of 1
    could not tell multiplying by the price from dividing by it."""

    def test_every_term_is_valued_at_the_asset_price(self):
        state = _usdc(
            asset_price_usd=2.0,
            total_assets=5 * UNIT,
            underlying_balance_on_vault=2 * UNIT,
            rewards_manager_balance=1 * UNIT,
        )
        validation = validate(state, 3 * UNIT)
        assert validation.asset_price_usd == 2.0
        recon = validation.reconciliation
        assert recon.balance_fuses_total_usd == 6.0
        assert recon.underlying_on_vault_usd == 4.0
        assert recon.rewards_manager_balance_usd == 2.0
        assert recon.sum_usd == 12.0
        assert recon.on_chain_total_assets_usd == 10.0
        assert recon.delta_usd == 2.0

    def test_a_netted_fee_is_subtracted_in_usd_too(self):
        # Pre-#475: totalAssets = stored gross (3 + 2 + 1) - fee (1) = 5.
        state = _usdc(
            asset_price_usd=2.0,
            total_assets=5 * UNIT,
            underlying_balance_on_vault=2 * UNIT,
            rewards_manager_balance=1 * UNIT,
            unrealized_management_fee=1 * UNIT,
            stored_markets_total=3 * UNIT,
        )
        recon = validate(state, 3 * UNIT).reconciliation
        assert recon.management_fee_netted == 1 * UNIT
        assert recon.management_fee_netted_usd == 2.0
        assert recon.sum_usd == 10.0
        assert recon.delta_usd == 0.0

    def test_pending_withdrawals_are_valued_at_the_asset_price(self):
        state = _usdc(
            asset_price_usd=2.0,
            total_assets=5 * UNIT,
            withdraw_manager_data=Queue(
                shares_to_release=1, shares_to_release_assets=3 * UNIT
            ),
        )
        recon = validate(state, 5 * UNIT).reconciliation
        assert recon.pending_withdrawals == 3 * UNIT
        assert recon.pending_withdrawals_usd == 6.0

    def test_without_a_price_every_usd_value_is_zero(self):
        state = _usdc(
            asset_price_usd=None,
            total_assets=5 * UNIT,
            underlying_balance_on_vault=2 * UNIT,
            rewards_manager_balance=1 * UNIT,
        )
        recon = validate(state, 2 * UNIT).reconciliation
        assert (
            recon.balance_fuses_total_usd,
            recon.underlying_on_vault_usd,
            recon.rewards_manager_balance_usd,
            recon.sum_usd,
            recon.delta_usd,
        ) == (0.0, 0.0, 0.0, 0.0, 0.0)
        assert recon.on_chain_total_assets_usd is None


class TestPendingWithdrawalDiagnostic:
    """The pending-withdrawal warning explains a positive delta (markets not yet
    refreshed) only: it needs both a pending amount and sum above totalAssets."""

    # 1 wei of pending assets, and a 1-wei delta that is still 2% of totalAssets.
    @pytest.mark.parametrize(
        "pending,balance,expected",
        [
            (1, 51, True),
            (0, 51, False),
            (1, 49, False),
        ],
        ids=["pending-and-positive-delta", "no-pending", "negative-delta"],
    )
    def test_reported_exactly_with_pending_and_a_positive_delta(
        self, pending: int, balance: int, expected: bool
    ):
        state = State(
            total_assets=50,
            withdraw_manager_data=Queue(
                shares_to_release=1, shares_to_release_assets=pending
            ),
        )
        assert (("pending_withdrawals", "warning") in _checks(state, balance)) is (
            expected
        )

    def test_one_share_to_release_counts(self):
        state = State(
            total_assets=50,
            withdraw_manager_data=Queue(
                shares_to_release=1, shares_to_release_assets=7
            ),
        )
        assert validate(state, 50).reconciliation.pending_withdrawals == 7


class TestMarketStorageDriftThreshold:
    """Drift between the per-market caches and the stored global total warns
    only above one whole asset unit."""

    @pytest.mark.parametrize(
        "divergence,expected",
        [(UNIT, False), (UNIT + 1, True), (1000, False)],
        ids=["one-unit", "above-one-unit", "dust"],
    )
    def test_threshold_is_one_whole_unit(self, divergence: int, expected: bool):
        stored = 100 * UNIT
        state = _usdc(total_assets=stored, stored_markets_total=stored)
        checks = _checks(state, stored + divergence)
        assert (("market_storage_drift", "warning") in checks) is expected


def _lending(*markets: LendingMarketHealth, unreadable=()) -> State:
    return State(
        lending_health=VaultLendingHealth(
            markets=list(markets), unreadable=list(unreadable)
        )
    )


def _market(
    name: str,
    usage: float | None,
    health_factor: float | None = None,
    current_ltv: float | None = 0.5,
) -> LendingMarketHealth:
    return LendingMarketHealth(
        protocol="morpho",
        market_id=MarketId(MORPHO),
        market_name=name,
        current_ltv=current_ltv,
        max_ltv=0.86,
        health_factor=health_factor,
        total_collateral_usd=None,
        total_debt_usd=None,
        ltv_usage_percent=usage,
    )


def _lending_messages(state: State) -> list[str]:
    return [
        f.message
        for f in validate(state, 100 * 10**18).findings
        if f.check == "lending_health"
    ]


class TestLendingHealthLines:
    def test_a_row_without_metrics_does_not_hide_the_rows_after_it(self):
        state = _lending(_market("EMPTY", None), _market("RISKY", 95.0))
        (message,) = _lending_messages(state)
        assert "RISKY" in message

    def test_unknown_values_render_as_question_marks_and_no_health_factor(self):
        state = _lending(_market("RISKY", 95.0, current_ltv=None))
        (message,) = _lending_messages(state)
        assert message.endswith("morpho RISKY: LTV ?/0.8600 (95.0% usage)")

    @pytest.mark.parametrize(
        "substrate_id,suffix",
        [
            ("0x" + "ab" * 32, " (0x" + "ab" * 32 + "): health unknown"),
            (None, "MKT: health unknown"),
        ],
        ids=["with-substrate", "without-substrate"],
    )
    def test_an_unreadable_market_names_its_substrate_when_known(
        self, substrate_id: str | None, suffix: str
    ):
        unreadable = UnreadableLendingMarket(
            protocol="morpho",
            market_id=MarketId(MORPHO),
            market_name="MKT",
            reason="oracle price read failed: RpcResponseError",
            substrate_id=substrate_id,
        )
        (message,) = _lending_messages(_lending(unreadable=[unreadable]))
        assert suffix in message


class TestReconciliationEdges:
    def test_one_wei_of_rewards_or_netted_fee_is_named_in_the_terms(self):
        state = State(
            total_assets=50,
            rewards_manager_balance=1,
            unrealized_management_fee=1,
            stored_markets_total=50,
        )
        (finding,) = [
            f
            for f in validate(state, 60).findings
            if f.check == "total_assets_reconciliation"
        ]
        assert finding.message.startswith(
            "Balance fuses + underlying + rewards manager - unrealized management fee ="
        )

    def test_one_wei_of_idle_underlying_has_a_usd_value(self):
        state = State(underlying_balance_on_vault=1, asset_price_usd=2.0)
        assert validate(state, 100 * 10**18).reconciliation.underlying_on_vault_usd > 0

    def test_no_shares_to_release_means_no_pending_withdrawals(self):
        state = State(
            withdraw_manager_data=Queue(shares_to_release=0, shares_to_release_assets=7)
        )
        assert validate(state, 100 * 10**18).reconciliation.pending_withdrawals == 0


@dataclass
class WhitelistState(State):
    """The snapshot fields the whitelist check reads besides `State`'s."""

    fuses: list[FuseAddress] = field(default_factory=list)


class TestFuseWhitelistWiring:
    """`validate_vault` reads the whitelist at the snapshot's block, for the
    vault's action and balance fuses, and its issues reach the findings."""

    WHITELIST = FuseWhitelist(to_checksum_address("0x" + "aa" * 20))
    BALANCE = FuseAddress(to_checksum_address("0x" + "01".rjust(40, "0")))

    def _check(self) -> FuseWhitelistCheck:
        entry = WhitelistEntry(
            self.BALANCE, FuseState.DEPRECATED, 36, "AaveV3BalanceFuse", 0
        )
        return FuseWhitelistCheck(
            whitelist=self.WHITELIST.address,
            entries={self.BALANCE: entry},
            market_fuses={},
        )

    def test_issues_of_the_snapshot_fuses_reach_the_findings(self):
        state = WhitelistState(
            block_number=123,
            fuses=[FuseAddress(FUSE), self.BALANCE],
            balance_fuses=[BalanceFuse(AAVE, self.BALANCE)],
            fuse_markets={FuseAddress(FUSE): AAVE},
            market_balances={AAVE: 100 * 10**18},
        )
        ctx = MagicMock()
        with (
            patch(
                "ipor_fusion.validation.fetch_vault_data",
                return_value=state,
                autospec=True,
            ),
            patch(
                "ipor_fusion.validation.fuse_whitelist_for_chain",
                return_value=self.WHITELIST,
                autospec=True,
            ) as for_chain,
            patch(
                "ipor_fusion.validation.check_fuses",
                return_value=self._check(),
                autospec=True,
            ) as check_fuses,
        ):
            validation = validate_vault(ctx, VAULT)

        for_chain.assert_called_once_with(state.chain_id)
        ctx.at_block.assert_called_once_with(123)
        check_fuses.assert_called_once_with(
            ctx.at_block.return_value,
            self.WHITELIST,
            {FuseAddress(FUSE): AAVE, self.BALANCE: AAVE},
        )
        (finding,) = [f for f in validation.findings if f.check == "fuse_whitelist"]
        assert finding.severity == "warning"
        assert f"balance fuse {self.BALANCE}" in finding.message

    def test_a_clean_vault_gets_one_ok_line(self):
        state = WhitelistState(fuse_markets={}, balance_fuses=[])
        clean = FuseWhitelistCheck(
            whitelist=self.WHITELIST.address, entries={}, market_fuses={}
        )
        with (
            patch(
                "ipor_fusion.validation.fetch_vault_data",
                return_value=state,
                autospec=True,
            ),
            patch(
                "ipor_fusion.validation.fuse_whitelist_for_chain",
                return_value=self.WHITELIST,
                autospec=True,
            ),
            patch(
                "ipor_fusion.validation.check_fuses", return_value=clean, autospec=True
            ),
        ):
            validation = validate_vault(MagicMock(), VAULT)

        assert [
            (f.check, f.severity, f.message)
            for f in validation.findings
            if f.check in {"fuse_whitelist", "incomplete_read"}
        ] == [("fuse_whitelist", "ok", "Every fuse is active in the Fuse Whitelist")]

    def test_an_unreadable_whitelist_is_one_incomplete_read(self):
        state = WhitelistState()
        with (
            patch(
                "ipor_fusion.validation.fetch_vault_data",
                return_value=state,
                autospec=True,
            ),
            patch(
                "ipor_fusion.validation.fuse_whitelist_for_chain",
                side_effect=AddressRegistryError("offline"),
                autospec=True,
            ),
        ):
            validation = validate_vault(MagicMock(), VAULT)

        assert [
            (f.check, f.severity, f.message)
            for f in validation.findings
            if f.check in {"fuse_whitelist", "incomplete_read"}
        ] == [
            (
                "incomplete_read",
                "warning",
                "WARNING — Fuse Whitelist (AddressRegistryError) could not be read:"
                " the vault's fuses were not checked against it",
            )
        ]
