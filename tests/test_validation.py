"""Public vault validation API: verdict derivation, finding routing, the
reconciliation, ERC20 holdings and the `validate_vault` orchestration.

States are plain test dataclasses satisfying `VaultState`, so nothing here
depends on the CLI's fetch types.
"""

from __future__ import annotations

import dataclasses
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from fractions import Fraction
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from _multicall import multicall_aware
from _validation import holding, validate
from eth_abi import decode, encode
from eth_utils import function_signature_to_4byte_selector, to_checksum_address
from hypothesis import example, given, settings
from hypothesis import strategies as st

from ipor_fusion import (
    BalanceFuse,
    Erc20Holdings,
    Finding,
    LendingMarketHealth,
    UnaccountedPoolDebt,
    UnpriceableCheck,
    UnreadableLendingMarket,
    VaultLendingHealth,
    VaultValidation,
    Web3Context,
    validate_vault,
    vault_data,
)
from ipor_fusion.cache import NullCache
from ipor_fusion.core.oracle import price_oracle_middleware
from ipor_fusion.errors import ContractRevertError, RpcResponseError
from ipor_fusion.fuse_whitelist import FuseState, FuseWhitelistCheck, WhitelistEntry
from ipor_fusion.fuses.async_action import AsyncActionSubstrates
from ipor_fusion.market_ids import IporFusionMarkets
from ipor_fusion.types import Amount, ChainId, MarketId
from ipor_fusion.validation import (
    GET_MARKET_SUBSTRATES,
    Reconciliation,
    validate_vault_state,
)
from ipor_fusion.vault_data import VaultData, _MarketReads, _VaultReads
from ipor_fusion.vault_erc20 import (
    _Asset,
    _erc20_holdings,
    _Erc20Market,
    _read_erc20_market,
    _TokenRead,
)


def _addr(suffix: str) -> str:
    return to_checksum_address("0x" + suffix.rjust(40, "0"))


VAULT = _addr("1111")
ASSET = _addr("a1")
ORACLE = _addr("0c")
TOKEN = _addr("b1")
OTHER = _addr("b2")
FUSE = _addr("f1")
ORPHAN_FUSE = _addr("f5")
AAVE = IporFusionMarkets.AAVE_V3
MORPHO = IporFusionMarkets.MORPHO
ERC20_MARKET = IporFusionMarkets.ERC20_VAULT_BALANCE
# A token whose value matches the market's cached value but for float rounding.
ASSET_PRICE = 2594.826591677957
ROUNDED_BALANCE = 3663278943628990
ROUNDED_PRICE = 2269.8825
ROUNDED_CACHE = 3204535051949216
WAD = 10**18
UINT256_MAX = 2**256 - 1


def _substrate(address: str) -> bytes:
    return bytes(12) + bytes.fromhex(address[2:])


def test_term_finance_holding_key_does_not_cover_the_repo_token() -> None:
    market = IporFusionMarkets.TERM_FINANCE
    state = State(
        balance_fuses=[BalanceFuse(market, FUSE)],
        market_substrates={market: [b"\x02" + bytes(11) + bytes.fromhex(OTHER[2:])]},
    )
    erc20 = Erc20Holdings(tokens=(holding(TOKEN, balance=WAD, price_usd=1.0),))
    result = validate(state, 100 * WAD, erc20)
    assert "uncovered_erc20" in [finding.check for finding in result.findings]


@dataclass
class Queue:
    shares_to_release: int
    shares_to_release_assets: int | None = None


@dataclass
class Unpriceable:
    market_id: int
    token: str
    via: str
    zero_balance_reverts: bool
    position_open: bool | None = None
    morpho_collateral: bool = False
    price_source: str | None = None


@dataclass
class State:
    vault: str = VAULT
    chain_id: int = 1
    block_number: int = 100
    block_timestamp: int = 1_700_000_000
    asset: str = ASSET
    asset_symbol: str = "USDC"
    asset_decimals: int = 18
    asset_price_usd: float | None = 1.0
    total_assets: int = 100 * WAD
    underlying_balance_on_vault: int = 0
    rewards_manager_balance: int | None = 0
    unrealized_management_fee: int | None = None
    stored_markets_total: int | None = None
    price_oracle: str = ORACLE
    balance_fuses: list[BalanceFuse] = field(
        default_factory=lambda: [BalanceFuse(AAVE, FUSE)]
    )
    market_substrates: dict[int, list[bytes]] | None = None
    fuses: list[str] = field(default_factory=list)
    fuse_markets: dict[str, int] | None = None
    fuses: list[str] = field(default_factory=list)
    dependency_graph: dict[int, list[int]] | None = None
    withdraw_manager_data: Queue | None = None
    lending_health: VaultLendingHealth | None = None
    unpriceable_priced_tokens: list[Unpriceable] | None = None
    unimplemented_getters: list[str] = field(default_factory=list)
    failed_reads: list[str] = field(default_factory=list)
    market_balances: dict[int, int] = field(default_factory=dict)
    erc20: Erc20Holdings = field(default_factory=Erc20Holdings)


def _lending(health_factor: float | None, usage: float | None = 50.0):
    return VaultLendingHealth(
        markets=[
            LendingMarketHealth(
                protocol="morpho",
                market_id=MORPHO,
                market_name="MORPHO",
                current_ltv=0.5,
                max_ltv=0.86,
                health_factor=health_factor,
                total_collateral_usd=None,
                total_debt_usd=None,
                ltv_usage_percent=usage,
            )
        ]
    )


def _checks(validation: VaultValidation) -> list[tuple[str, str]]:
    return [(f.check, f.severity) for f in validation.findings]


def _incomplete_reads(validation: VaultValidation) -> list[Finding]:
    return [f for f in validation.findings if f.check == "incomplete_read"]


def _validation(*findings: Finding) -> VaultValidation:
    return dataclasses.replace(validate(State(total_assets=0)), findings=findings)


class TestVerdict:
    def test_no_findings_is_ok(self):
        validation = _validation()
        assert validation.verdict == "ok"
        assert (validation.criticals, validation.warnings, validation.ok) == (
            (),
            (),
            (),
        )

    def test_passing_checks_alone_are_ok(self):
        assert _validation(Finding("lending_health", "ok", "fine")).verdict == "ok"

    def test_any_warning_without_critical_is_warning(self):
        validation = _validation(
            Finding("lending_health", "ok", "fine"),
            Finding("missing_price_feed", "warning", "w"),
        )
        assert validation.verdict == "warning"
        assert validation.warnings == ("w",)
        assert validation.ok == ("fine",)

    def test_any_critical_is_critical(self):
        validation = _validation(
            Finding("missing_price_feed", "warning", "w1"),
            Finding("orphan_fuse", "critical", "c1"),
            Finding("erc20_cache_stale", "warning", "w2"),
            Finding("lending_health", "critical", "c2"),
        )
        assert validation.verdict == "critical"
        assert validation.criticals == ("c1", "c2")
        assert validation.warnings == ("w1", "w2")

    def test_derived_fields_are_not_constructor_arguments(self):
        names = {f.name for f in dataclasses.fields(VaultValidation) if not f.init}
        assert names == {"verdict", "criticals", "warnings", "ok"}

    def test_result_is_frozen(self):
        with pytest.raises(dataclasses.FrozenInstanceError):
            _validation().verdict = "critical"  # type: ignore[misc]


class TestRouting:
    def test_clean_vault_passes(self):
        validation = validate(State(), balance_fuses_total=100 * WAD)
        assert _checks(validation) == [("total_assets_reconciliation", "ok")]
        assert validation.verdict == "ok"

    def test_unimplemented_getter_is_warning(self):
        validation = validate(State(unimplemented_getters=[GET_MARKET_SUBSTRATES]))
        assert ("unimplemented_getter", "warning") in _checks(validation)

    def test_orphan_action_fuse_is_critical(self):
        state = State(fuse_markets={ORPHAN_FUSE: MORPHO}, total_assets=0)
        validation = validate(state)
        assert _checks(validation) == [("orphan_fuse", "critical")]
        assert ORPHAN_FUSE in validation.criticals[0]

    def test_missing_erc20_dependency_is_critical(self):
        state = State(
            total_assets=0,
            balance_fuses=[BalanceFuse(AAVE, FUSE), BalanceFuse(ERC20_MARKET, FUSE)],
            market_substrates={ERC20_MARKET: [_substrate(TOKEN)]},
            dependency_graph={AAVE: []},
        )
        assert _checks(validate(state)) == [("missing_erc20_dependency", "critical")]

    def test_hyperlend_asset_outside_erc20_market_is_a_warning(self):
        hyperlend = IporFusionMarkets.HYPERLEND
        max_ltv = ((1 << 248) | 8 * 10**17).to_bytes(32, "big")
        state = State(
            total_assets=0,
            balance_fuses=[BalanceFuse(hyperlend, FUSE)],
            market_substrates={
                hyperlend: [_substrate(TOKEN), _substrate(ASSET), max_ltv]
            },
            dependency_graph={hyperlend: []},
        )
        validation = validate(state)
        assert _checks(validation) == [("untracked_erc20_asset", "warning")]
        (line,) = validation.warnings
        assert TOKEN.lower() in line.lower()
        assert ASSET.lower() not in line.lower()
        assert line.endswith(
            "fix: register an Erc20BalanceFuse for market 7, then grant it as a "
            "substrate of ERC20_VAULT_BALANCE (7), then add the dependency edge "
            "63 -> 7"
        )

    def test_hyperlend_asset_fix_names_only_the_missing_part(self):
        hyperlend = IporFusionMarkets.HYPERLEND
        state = State(
            total_assets=0,
            balance_fuses=[
                BalanceFuse(hyperlend, FUSE),
                BalanceFuse(AAVE, FUSE),
                BalanceFuse(ERC20_MARKET, FUSE),
            ],
            market_substrates={hyperlend: [_substrate(TOKEN)]},
            # A transitive edge refreshes market 7 as well.
            dependency_graph={hyperlend: [AAVE], AAVE: [ERC20_MARKET]},
        )
        (line,) = validate(state).warnings
        assert line.endswith("fix: grant it as a substrate of ERC20_VAULT_BALANCE (7)")

    def test_hyperlend_asset_tracked_by_erc20_market_is_clean(self):
        hyperlend = IporFusionMarkets.HYPERLEND
        state = State(
            total_assets=0,
            balance_fuses=[
                BalanceFuse(hyperlend, FUSE),
                BalanceFuse(ERC20_MARKET, FUSE),
            ],
            market_substrates={
                hyperlend: [_substrate(TOKEN)],
                ERC20_MARKET: [_substrate(TOKEN)],
            },
            dependency_graph={hyperlend: [ERC20_MARKET]},
        )
        assert _checks(validate(state)) == []

    def test_hyperlend_transitive_erc20_dependency_is_clean(self):
        """The vault expands the graph transitively, so 63 -> AAVE -> 7
        refreshes market 7: the configuration the fix hint leads to is clean."""
        hyperlend = IporFusionMarkets.HYPERLEND
        state = State(
            total_assets=0,
            balance_fuses=[
                BalanceFuse(hyperlend, FUSE),
                BalanceFuse(AAVE, FUSE),
                BalanceFuse(ERC20_MARKET, FUSE),
            ],
            market_substrates={
                hyperlend: [_substrate(TOKEN)],
                ERC20_MARKET: [_substrate(TOKEN)],
            },
            dependency_graph={hyperlend: [AAVE], AAVE: [ERC20_MARKET]},
        )
        assert _checks(validate(state)) == []

    @pytest.mark.parametrize(
        "substrates",
        [
            # Only the underlying on Hyperlend: no token check applies.
            {IporFusionMarkets.HYPERLEND: [_substrate(ASSET)]},
            {
                IporFusionMarkets.HYPERLEND: [_substrate(TOKEN)],
                ERC20_MARKET: [_substrate(TOKEN)],
            },
        ],
        ids=["underlying_only", "asset_tracked"],
    )
    def test_dependency_on_a_market_without_balance_fuse_is_critical(self, substrates):
        hyperlend = IporFusionMarkets.HYPERLEND
        state = State(
            total_assets=0,
            balance_fuses=[BalanceFuse(hyperlend, FUSE), BalanceFuse(AAVE, FUSE)],
            market_substrates=substrates,
            dependency_graph={hyperlend: [AAVE], AAVE: [ERC20_MARKET]},
        )
        validation = validate(state)
        assert _checks(validation) == [("dependency_without_balance_fuse", "critical")]
        (line,) = validation.criticals
        assert "market ERC20_VAULT_BALANCE (7) has no balance fuse" in line
        assert "dependency of AAVE_V3 (1)" in line
        assert "MarketWithoutBalanceFuse(7)" in line

    def test_an_edge_to_market_62_is_only_to_be_removed(self):
        # IporFusionMarkets.sol: market 62 has no fuses and allows no edge.
        lender = IporFusionMarkets.RESERVE_VAULT
        state = State(
            total_assets=0,
            balance_fuses=[BalanceFuse(lender, FUSE)],
            dependency_graph={lender: [IporFusionMarkets.RESERVE_VAULT_BOOST]},
        )
        validation = validate(state)
        assert _checks(validation) == [("dependency_without_balance_fuse", "critical")]
        (line,) = validation.criticals
        assert "dependency of RESERVE_VAULT (61)" in line
        assert "fix: remove the edge" in line
        assert "register a balance fuse" not in line

    def test_dependency_targets_with_balance_fuses_are_clean(self):
        state = State(
            total_assets=0,
            balance_fuses=[BalanceFuse(AAVE, FUSE), BalanceFuse(ERC20_MARKET, FUSE)],
            # Market id 0 terminates the on-chain list and is never refreshed.
            dependency_graph={AAVE: [ERC20_MARKET, 0]},
        )
        assert _checks(validate(state)) == []

    @pytest.mark.parametrize(
        ("market", "word"),
        [
            (IporFusionMarkets.COMPOUND_V3_USDC, "high"),
            (IporFusionMarkets.ERC4626_0001, "high"),
            (IporFusionMarkets.DOLOMITE, "low"),
            (IporFusionMarkets.EXTERNAL_STATE, "asset"),
            (IporFusionMarkets.UNIVERSAL_TOKEN_SWAPPER, "swapper"),
            (IporFusionMarkets.ODOS_SWAPPER, "odos"),
            (IporFusionMarkets.ENSO, "low"),
            (IporFusionMarkets.LOTUS_ERC4626_WRAP, "high"),
        ],
    )
    def test_noncanonical_word_is_a_warning(self, market, word):
        address = bytes.fromhex(ASSET[2:])
        dirty = {
            "high": b"\x07" + bytes(11) + address,
            "low": address + bytes(11) + b"\x07",
            "asset": b"\x01\x07" + bytes(10) + address,
            "swapper": b"\x00" * 4 + b"\x07" + bytes(7) + address,
            "odos": b"\x01\x07" + bytes(10) + address,
        }[word]
        state = State(
            total_assets=0,
            balance_fuses=[BalanceFuse(market, FUSE)],
            market_substrates={market: [dirty]},
        )
        validation = validate(state)
        assert _checks(validation) == [("malformed_substrate", "warning")]
        (line,) = validation.warnings
        assert f"substrate 0x{dirty.hex()} is not a canonical word" in line
        assert "no action reads it as a grant" in line

    @pytest.mark.parametrize(
        ("market", "word"),
        [
            # A canonical word, a word whose upper bits the contracts drop and
            # a type the SDK does not know.
            (IporFusionMarkets.COMPOUND_V3_USDC, _substrate(ASSET)),
            (IporFusionMarkets.MOONWELL, b"\x07" + _substrate(ASSET)[1:]),
            (IporFusionMarkets.CROSSCHAIN, b"\x09" + bytes(11) + bytes(20)),
        ],
    )
    def test_words_that_are_not_noncanonical_are_silent(self, market, word):
        state = State(
            total_assets=0,
            balance_fuses=[BalanceFuse(market, FUSE)],
            market_substrates={market: [word]},
        )
        assert _checks(validate(state)) == []

    def test_hyperlend_malformed_words_are_warnings(self):
        hyperlend = IporFusionMarkets.HYPERLEND
        max_ltv = ((1 << 248) | 8 * 10**17).to_bytes(32, "big")
        dirty_max_ltv = ((1 << 248) | (1 << 64) | 5).to_bytes(32, "big")
        dirty_asset = ((1 << 200) | int(ASSET, 16)).to_bytes(32, "big")
        unknown_tag = (2 << 248).to_bytes(32, "big")
        state = State(
            total_assets=0,
            balance_fuses=[BalanceFuse(hyperlend, FUSE)],
            market_substrates={
                hyperlend: [
                    _substrate(ASSET),
                    max_ltv,
                    dirty_max_ltv,
                    dirty_asset,
                    unknown_tag,
                    bytes(32),
                ]
            },
        )
        validation = validate(state)
        assert _checks(validation) == [("malformed_substrate", "warning")] * 4
        cap, asset, tag, zero = validation.warnings
        assert f"substrate 0x{dirty_max_ltv.hex()} is a MaxLtv word" in cap
        assert "HyperlendInvalidMaxLtvSubstrate" in cap
        for line, raw in ((asset, dirty_asset), (tag, unknown_tag), (zero, bytes(32))):
            assert f"substrate 0x{raw.hex()} is neither an Asset nor a MaxLtv" in line

    @pytest.mark.parametrize(
        ("token", "severity"),
        [
            (
                Unpriceable(AAVE, TOKEN, "reserve", zero_balance_reverts=True),
                "critical",
            ),
            (
                Unpriceable(AAVE, TOKEN, "reserve", False, position_open=True),
                "critical",
            ),
            (
                Unpriceable(AAVE, TOKEN, "reserve", False, position_open=False),
                "warning",
            ),
            (Unpriceable(AAVE, TOKEN, "reserve", False), "warning"),
        ],
    )
    def test_unpriceable_token(self, token: Unpriceable, severity: str):
        validation = validate(State(total_assets=0, unpriceable_priced_tokens=[token]))
        assert _checks(validation) == [("unpriceable_token", severity)]

    @pytest.mark.parametrize(
        ("health_factor", "severity"),
        [(1.6, "ok"), (1.08, "warning"), (1.03, "critical")],
    )
    def test_lending_health(self, health_factor: float, severity: str):
        validation = validate(
            State(total_assets=0, lending_health=_lending(health_factor))
        )
        assert _checks(validation) == [("lending_health", severity)]
        assert validation.lending_health is not None

    def test_near_liquidation_makes_the_verdict_critical(self):
        validation = validate(State(total_assets=0, lending_health=_lending(1.03)))
        assert validation.verdict == "critical"
        assert "NEAR LIQUIDATION" in validation.criticals[0]

    def test_lending_market_without_usage_is_skipped(self):
        state = State(total_assets=0, lending_health=_lending(None, usage=None))
        assert validate(state).findings == ()

    def test_debt_against_a_zero_limit_is_critical_without_a_usage(self):
        state = State(total_assets=0, lending_health=_lending(0.0, usage=None))
        validation = validate(state)
        assert validation.verdict == "critical"
        assert "(? usage)" in validation.criticals[0]

    def test_total_assets_mismatch_with_pending_withdrawals_and_drift(self):
        state = State(
            withdraw_manager_data=Queue(
                shares_to_release=29 * WAD, shares_to_release_assets=30 * WAD
            )
        )
        validation = validate(state, 150 * WAD)
        assert _checks(validation) == [
            ("total_assets_reconciliation", "warning"),
            ("pending_withdrawals", "warning"),
            ("market_storage_drift", "warning"),
        ]

    def test_uncovered_erc20_is_one_multiline_warning(self):
        erc20 = Erc20Holdings(
            tokens=(
                holding(TOKEN, "AAA", balance=WAD, price_usd=2.0),
                holding(OTHER, "BBB", balance=WAD, price_usd=3.0),
            )
        )
        validation = validate(State(), 100 * WAD, erc20)
        assert ("uncovered_erc20", "warning") in _checks(validation)
        (message,) = [
            f.message for f in validation.findings if f.check == "uncovered_erc20"
        ]
        heading, *rows = message.split("\n")
        assert heading == "ERC20 holdings not covered by balance fuses:"
        assert [row.split()[0] for row in rows] == ["AAA", "BBB"]

    def test_rounding_gap_to_the_cache_is_not_uncovered(self):
        state = _erc20_state(asset_price_usd=ASSET_PRICE)
        erc20 = Erc20Holdings(
            tokens=(holding(TOKEN, balance=ROUNDED_BALANCE, price_usd=ROUNDED_PRICE),),
            value_in_asset=ROUNDED_CACHE,
            market_cached_value=ROUNDED_CACHE,
        )
        validation = validate(state, 100 * WAD, erc20)
        assert "uncovered_erc20" not in [check for check, _ in _checks(validation)]

    def test_stale_erc20_cache_and_missing_price_feed(self):
        erc20 = Erc20Holdings(
            value_in_asset=50 * WAD,
            market_cached_value=WAD,
            unpriced_tokens=(f"{TOKEN} (TKN)",),
        )
        validation = validate(State(), 100 * WAD, erc20)
        assert _checks(validation) == [
            ("total_assets_reconciliation", "ok"),
            ("erc20_cache_stale", "warning"),
            ("missing_price_feed", "warning"),
        ]


class TestIncompleteReads:
    def test_a_failed_validation_input_is_a_warning_not_ok(self):
        state = State(failed_reads=["lending_health", "unpriceable_priced_tokens"])
        validation = validate(state, 100 * WAD)
        incomplete = [f for f in validation.findings if f.check == "incomplete_read"]
        assert [f.severity for f in incomplete] == ["warning", "warning"]
        assert "lending_health could not be read" in incomplete[0].message
        assert validation.verdict == "warning"

    def test_a_substrate_the_price_check_missed_is_named(self):
        read = f"unpriceable_priced_tokens: Morpho position in market 0x{'ab' * 32}"
        (finding,) = [
            f
            for f in validate(State(failed_reads=[read]), 100 * WAD).findings
            if f.check == "incomplete_read"
        ]
        assert finding.message.startswith(
            "WARNING — unpriceable_priced_tokens (Morpho position in market 0x"
        )

    def test_an_unreadable_lending_market_is_a_warning(self):
        health = VaultLendingHealth(
            markets=[],
            unreadable=[
                UnreadableLendingMarket(
                    protocol="morpho",
                    market_id=MarketId(14),
                    market_name="MORPHO",
                    reason="oracle price read failed: RpcResponseError",
                    substrate_id="0x" + "ab" * 32,
                )
            ],
        )
        validation = validate(State(lending_health=health), 100 * WAD)
        (finding,) = [f for f in validation.findings if f.check == "lending_health"]
        assert finding.severity == "warning"
        assert "health unknown, oracle price read failed" in finding.message
        assert validation.verdict == "warning"


class TestEulerPoolDebt:
    def test_pool_debt_the_balance_fuse_leaves_out_is_a_warning(self):
        pool = "0x" + "15" * 20
        vault = "0x" + "dc" * 20
        sub_account = "0x" + "3e" * 20
        health = _lending(1.1703)
        health.unaccounted_debts = [
            UnaccountedPoolDebt(
                market_id=MarketId(11),
                market_name="EULER_V2",
                sub_account=sub_account,
                pool=pool,
                borrow_vault=vault,
                debt=Amount(5),
            )
        ]
        validation = validate(State(total_assets=0, lending_health=health))

        (finding,) = [
            f for f in validation.findings if f.check == "euler_pool_debt_not_accounted"
        ]
        assert finding.severity == "warning"
        for name in (pool, vault, sub_account, "may be overstated"):
            assert name in finding.message
        assert validation.verdict == "warning"


class TestReconciliation:
    def test_unmatched_total_assets_does_not_infer_netting(self) -> None:
        state = State(
            total_assets=96 * WAD,
            underlying_balance_on_vault=10 * WAD,
            unrealized_management_fee=3 * WAD,
            stored_markets_total=90 * WAD,
        )
        recon = validate(state, 90 * WAD).reconciliation
        assert recon.management_fee_netted == 0
        assert recon.sum == 100 * WAD
        assert recon.delta == 4 * WAD

    @pytest.mark.parametrize(
        "delta,severity",
        [
            (99, "ok"),
            (100, "warning"),
            (101, "warning"),
            (-99, "ok"),
            (-100, "warning"),
            (-101, "warning"),
        ],
    )
    def test_one_percent_boundary(self, delta: int, severity: str) -> None:
        validation = validate(State(total_assets=10_000), 10_000 + delta)
        assert validation.reconciliation.delta == delta
        assert validation.reconciliation.delta_percent == pytest.approx(
            abs(delta) / 100, rel=0, abs=1e-14
        )
        assert [
            (f.check, f.severity)
            for f in validation.findings
            if f.check == "total_assets_reconciliation"
        ] == [("total_assets_reconciliation", severity)]

    def test_zero_total_assets_has_no_percentage_finding(self) -> None:
        validation = validate(State(total_assets=0), 0)
        assert validation.reconciliation.delta == 0
        assert validation.reconciliation.delta_percent == 0
        assert not [
            f for f in validation.findings if f.check == "total_assets_reconciliation"
        ]

    def test_the_rewards_manager_balance_is_part_of_total_assets(self):
        state = State(
            total_assets=100 * WAD,
            underlying_balance_on_vault=10 * WAD,
            rewards_manager_balance=5 * WAD,
        )
        validation = validate(state, 85 * WAD)
        recon = validation.reconciliation
        assert recon.rewards_manager_balance == 5 * WAD
        assert recon.rewards_manager_balance_usd == 5.0
        assert recon.sum == 100 * WAD
        assert recon.delta == 0
        assert recon.implied_market_total == 85 * WAD
        assert recon.market_storage_divergence == 0
        assert validation.verdict == "ok"

    def test_a_netting_vault_reconciles_net_of_the_management_fee(self):
        # Contracts before ipor-fusion #475: totalAssets = gross - unrealized fee.
        state = State(
            total_assets=97 * WAD,
            underlying_balance_on_vault=10 * WAD,
            unrealized_management_fee=3 * WAD,
            stored_markets_total=90 * WAD,
        )
        validation = validate(state, 90 * WAD)
        recon = validation.reconciliation
        assert recon.management_fee_netted == 3 * WAD
        assert recon.management_fee_netted_usd == 3.0
        assert recon.sum == 97 * WAD
        assert recon.delta == 0
        assert recon.implied_market_total == 90 * WAD
        assert recon.market_storage_divergence == 0
        assert validation.verdict == "ok"
        (line,) = [
            f.message
            for f in validation.findings
            if f.check == "total_assets_reconciliation"
        ]
        assert line.startswith(
            "Balance fuses + underlying - unrealized management fee = 97"
        )

    def test_a_gross_vault_does_not_net_its_management_fee(self):
        # ipor-fusion #475 and later: totalAssets is gross despite an accrued fee.
        state = State(
            total_assets=100 * WAD,
            underlying_balance_on_vault=10 * WAD,
            unrealized_management_fee=3 * WAD,
            stored_markets_total=90 * WAD,
        )
        recon = validate(state, 90 * WAD).reconciliation
        assert recon.management_fee_netted == 0
        assert recon.delta == 0

    def test_market_drift_equal_to_the_fee_is_not_taken_for_the_fee(self):
        # A gross vault whose stored global total (87) lags the per-market
        # caches (90) by exactly the accrued fee (3): drift, not netting.
        state = State(
            total_assets=97 * WAD,
            underlying_balance_on_vault=10 * WAD,
            unrealized_management_fee=3 * WAD,
            stored_markets_total=87 * WAD,
        )
        validation = validate(state, 90 * WAD)
        recon = validation.reconciliation
        assert recon.management_fee_netted == 0
        assert recon.delta == 3 * WAD
        assert recon.implied_market_total == 87 * WAD
        assert "market_storage_drift" in {f.check for f in validation.findings}

    def test_a_fee_above_gross_nets_to_zero_total_assets(self):
        state = State(
            total_assets=0,
            unrealized_management_fee=5 * WAD,
            stored_markets_total=2 * WAD,
        )
        recon = validate(state, 2 * WAD).reconciliation
        assert recon.management_fee_netted == 2 * WAD
        assert recon.sum == 0

    def test_a_fee_above_the_stale_market_caches_gives_a_negative_sum(self):
        state = State(
            total_assets=45 * WAD // 10,
            unrealized_management_fee=55 * WAD // 10,
            stored_markets_total=10 * WAD,
        )
        validation = validate(state, 0)
        assert validation.reconciliation.sum == -55 * WAD // 10
        (line,) = [
            f.message
            for f in validation.findings
            if f.check == "total_assets_reconciliation"
        ]
        assert line.startswith(
            "Balance fuses + underlying - unrealized management fee = -5.5 "
        )

    def test_without_the_stored_total_nothing_is_netted(self):
        state = State(total_assets=97 * WAD, unrealized_management_fee=3 * WAD)
        recon = validate(state, 100 * WAD).reconciliation
        assert recon.management_fee_netted == 0
        assert recon.delta == 3 * WAD

    def test_an_unread_management_fee_nets_nothing(self):
        state = State(total_assets=97 * WAD, unrealized_management_fee=None)
        recon = validate(state, 100 * WAD).reconciliation
        assert recon.management_fee_netted == 0
        assert recon.delta == 3 * WAD

    def test_an_unreadable_rewards_manager_balance_warns(self):
        state = State(total_assets=100 * WAD, rewards_manager_balance=None)
        validation = validate(state, 100 * WAD)
        assert validation.reconciliation.rewards_manager_balance == 0
        (finding,) = [
            f for f in validation.findings if f.check == "rewards_manager_balance"
        ]
        assert finding.severity == "warning"
        assert validation.verdict == "warning"

    def test_an_unknown_rewards_balance_is_not_called_market_drift(self):
        state = State(total_assets=100 * WAD, rewards_manager_balance=None)
        checks = {f.check for f in validate(state, 90 * WAD).findings}
        assert "rewards_manager_balance" in checks
        assert "total_assets_reconciliation" in checks
        assert "market_storage_drift" not in checks

    def test_the_reconciliation_line_names_the_rewards_manager(self):
        state = State(total_assets=100 * WAD, rewards_manager_balance=5 * WAD)
        (finding,) = [
            f
            for f in validate(state, 95 * WAD).findings
            if f.check == "total_assets_reconciliation"
        ]
        assert finding.message.startswith(
            "Balance fuses + underlying + rewards manager = 100"
        )

    def test_balances_sum_once_per_market_with_idle_underlying(self):
        state = State(total_assets=100 * WAD, underlying_balance_on_vault=10 * WAD)
        recon = validate(state, 89 * WAD).reconciliation
        assert recon == Reconciliation(
            balance_fuses_total=89 * WAD,
            balance_fuses_total_usd=89.0,
            underlying_on_vault=10 * WAD,
            underlying_on_vault_usd=10.0,
            rewards_manager_balance=0,
            rewards_manager_balance_usd=0.0,
            management_fee_netted=0,
            management_fee_netted_usd=0.0,
            erc20_direct_total=0,
            erc20_direct_total_usd=0.0,
            sum=99 * WAD,
            sum_usd=99.0,
            on_chain_total_assets=100 * WAD,
            on_chain_total_assets_usd=100.0,
            delta=-(WAD),
            delta_usd=1.0,
            delta_percent=1.0,
            pending_withdrawals=0,
            pending_withdrawals_usd=0.0,
            implied_market_total=90 * WAD,
        )
        assert recon.market_storage_divergence == -(WAD)

    def test_without_asset_price_usd_values_are_zero(self):
        recon = validate(State(asset_price_usd=None), 100 * WAD).reconciliation
        assert recon.on_chain_total_assets_usd is None
        assert (recon.sum_usd, recon.delta_usd) == (0.0, 0)

    def test_unreadable_pending_withdrawals_are_a_warning_not_a_silent_zero(self):
        state = State(
            withdraw_manager_data=Queue(
                shares_to_release=WAD, shares_to_release_assets=None
            )
        )
        validation = validate(state, 100 * WAD)
        assert validation.reconciliation.pending_withdrawals == 0
        assert [f.message for f in _incomplete_reads(validation)] == [
            "WARNING — the value of sharesToRelease could not be read: pending "
            "withdrawals count as 0 in the reconciliation"
        ]

    @pytest.mark.parametrize(
        "queue", [None, Queue(0, None), Queue(0, 0), Queue(WAD, 0), Queue(WAD, WAD)]
    )
    def test_known_pending_withdrawals_are_no_incomplete_read(self, queue):
        validation = validate(State(withdraw_manager_data=queue), 100 * WAD)
        assert _incomplete_reads(validation) == []


class TestUnreadValues:
    @pytest.mark.parametrize(
        "unread", [{"balance": None}, {"decimals": None}], ids=["balance", "decimals"]
    )
    def test_an_unreadable_token_is_named_once(self, unread):
        token = dataclasses.replace(holding(TOKEN, balance=WAD), **unread)
        read = holding(OTHER, symbol="OTH", balance=0)
        # A market can grant a token twice.
        erc20 = Erc20Holdings(tokens=(token, read, token))
        validation = validate(State(), 100 * WAD, erc20)
        assert [f.message for f in _incomplete_reads(validation)] == [
            f"WARNING — the balance or decimals of token {TOKEN} (TKN) could not be "
            "read: it is left out of the ERC20 holdings and their checks"
        ]

    @pytest.mark.parametrize("known", [None, {}, {FUSE: AAVE}])
    def test_a_fuse_without_a_market_is_reported_without_a_whitelist(self, known):
        state = State(fuses=[FUSE, ORPHAN_FUSE], fuse_markets=known)
        validation = validate(state, 100 * WAD)
        assert [f.message for f in _incomplete_reads(validation)] == [
            f"WARNING — MARKET_ID() of {ORPHAN_FUSE} could not be read: not checked "
            "for a missing balance fuse or against the Fuse Whitelist"
        ]

    def test_fuses_with_a_market_are_no_incomplete_read(self):
        state = State(fuses=[FUSE, ORPHAN_FUSE], fuse_markets={ORPHAN_FUSE: 0})
        assert _incomplete_reads(validate(state, 100 * WAD)) == []


def _selector(signature: str) -> bytes:
    return function_signature_to_4byte_selector(signature)


class _Chain:
    """eth_call answers for one vault, its ERC20 market tokens and oracle."""

    def __init__(self) -> None:
        self.blocks: list[Any] = []
        self.market_balances = {AAVE: 60 * WAD, ERC20_MARKET: 2 * WAD}
        self.balances = {ASSET: 5 * WAD, TOKEN: 3 * WAD, OTHER: WAD}
        self.prices = {ASSET: WAD, TOKEN: 2 * WAD}
        self.symbols = {TOKEN: "TKN"}
        self.symbol_reads = 0

    def handle(self, to: str, data: bytes) -> bytes:
        to = to_checksum_address(to)
        selector, args = data[:4], data[4:]
        if selector == _selector("symbol()"):
            self.symbol_reads += 1
        if to == VAULT and selector == _selector("totalAssetsInMarket(uint256)"):
            (market,) = decode(["uint256"], args)
            return encode(["uint256"], [self.market_balances[market]])
        if to == VAULT and selector == _selector("convertToAssets(uint256)"):
            (shares,) = decode(["uint256"], args)
            return encode(["uint256"], [shares])
        if to == ORACLE and selector == _selector("getAssetPrice(address)"):
            (token,) = decode(["address"], args)
            if (price := self.prices.get(to_checksum_address(token))) is None:
                raise ContractRevertError("no price")
            return encode(["uint256", "uint256"], [price, 18])
        if selector == _selector("decimals()") and to in self.balances:
            return encode(["uint8"], [18])
        if selector == _selector("balanceOf(address)") and to in self.balances:
            return encode(["uint256"], [self.balances[to]])
        if selector == _selector("symbol()") and to in self.symbols:
            return encode(["string"], [self.symbols[to]])
        raise ContractRevertError(f"unexpected call to {to}")

    def rpc(self) -> MagicMock:
        call = multicall_aware(self.handle)
        rpc = MagicMock()
        rpc.block_number.return_value = 777

        def eth_call(tx: dict, block: Any = None):
            self.blocks.append(block)
            return call(tx["to"], tx["data"])

        rpc.call.side_effect = eth_call
        rpc.get_code.side_effect = AssertionError("no per-token code read")
        return rpc


def _erc20_state(**overrides: Any) -> State:
    return replace(
        State(
            total_assets=67 * WAD,
            underlying_balance_on_vault=5 * WAD,
            balance_fuses=[
                BalanceFuse(AAVE, FUSE),
                BalanceFuse(ERC20_MARKET, FUSE),
                BalanceFuse(AAVE, ORPHAN_FUSE),
            ],
            market_substrates={
                ERC20_MARKET: [_substrate(ASSET), _substrate(TOKEN), _substrate(OTHER)]
            },
            dependency_graph={AAVE: [ERC20_MARKET]},
            withdraw_manager_data=Queue(shares_to_release=0),
        ),
        **overrides,
    )


class TestZeroTotalAssets:
    """totalAssets of zero has no percentage to compare against, yet the
    reconstructed sum can still disagree with it: the check stays silent only
    when the sum is zero too."""

    @staticmethod
    def _reconciliation(validation: VaultValidation) -> list[Finding]:
        return [
            f for f in validation.findings if f.check == "total_assets_reconciliation"
        ]

    @pytest.mark.parametrize(
        "state,balance",
        [
            (State(total_assets=0), 2 * WAD),
            (State(total_assets=0, underlying_balance_on_vault=2 * WAD), 0),
            (State(total_assets=0, rewards_manager_balance=2 * WAD), 0),
        ],
        ids=["balance-fuses", "underlying", "rewards"],
    )
    def test_a_positive_term_against_zero_warns(self, state: State, balance: int):
        (finding,) = self._reconciliation(validate(state, balance))
        assert finding.severity == "warning"
        assert finding.message.endswith("vs totalAssets 0.0 USDC (n/a)")

    def test_a_fee_exhausting_gross_with_matching_caches_is_silent(self):
        state = State(
            total_assets=0,
            unrealized_management_fee=5 * WAD,
            stored_markets_total=2 * WAD,
        )
        validation = validate(state, 2 * WAD)
        assert validation.reconciliation.sum == 0
        assert self._reconciliation(validation) == []

    @pytest.mark.parametrize("per_market", [1 * WAD, 3 * WAD])
    def test_cache_drift_under_fee_exhaustion_warns_either_way(self, per_market: int):
        state = State(
            total_assets=0,
            unrealized_management_fee=5 * WAD,
            stored_markets_total=2 * WAD,
        )
        validation = validate(state, per_market)
        assert validation.reconciliation.sum == per_market - 2 * WAD
        (finding,) = self._reconciliation(validation)
        assert finding.severity == "warning"
        assert "unrealized management fee" in finding.message

    def test_storage_drift_is_still_reported(self):
        state = State(
            total_assets=0,
            unrealized_management_fee=5 * WAD,
            stored_markets_total=2 * WAD,
        )
        checks = _checks(validate(state, 5 * WAD))
        assert ("total_assets_reconciliation", "warning") in checks
        assert ("market_storage_drift", "warning") in checks

    @given(
        per_market=st.integers(0, 10**6),
        underlying=st.integers(0, 10**6),
        rewards=st.integers(0, 10**6),
        stored=st.one_of(st.none(), st.integers(0, 10**6)),
        fee=st.one_of(st.none(), st.integers(0, 10**6)),
        exhausting=st.booleans(),
    )
    def test_silent_exactly_when_the_sum_is_zero(
        self,
        per_market: int,
        underlying: int,
        rewards: int,
        stored: int | None,
        fee: int | None,
        exhausting: bool,
    ):
        # A fee at least the stored gross is the only way totalAssets nets to
        # zero; reach it on purpose, with caches that may or may not agree.
        if exhausting and stored is not None:
            fee = stored + underlying + rewards + (fee or 0)
        state = State(
            total_assets=0,
            asset_decimals=6,
            underlying_balance_on_vault=underlying,
            rewards_manager_balance=rewards,
            stored_markets_total=stored,
            unrealized_management_fee=fee,
        )
        validation = validate(state, per_market)
        findings = self._reconciliation(validation)
        if validation.reconciliation.sum == 0:
            assert findings == []
        else:
            assert [(f.severity, f.message.endswith("(n/a)")) for f in findings] == [
                ("warning", True)
            ]

    @pytest.mark.parametrize(
        "state,balance,delta",
        [
            (State(total_assets=0), 2 * WAD, 2 * WAD),
            (
                State(
                    total_assets=0,
                    unrealized_management_fee=5 * WAD,
                    stored_markets_total=2 * WAD,
                ),
                1 * WAD,
                -1 * WAD,
            ),
        ],
        ids=["positive", "negative"],
    )
    def test_a_nonzero_delta_against_zero_has_no_percent(
        self, state: State, balance: int, delta: int
    ):
        recon = validate(state, balance).reconciliation
        assert recon.delta == delta
        assert recon.delta_percent_or_none is None
        assert recon.delta_percent == 0.0

    def test_zero_against_zero_is_agreement(self):
        assert (
            validate(State(total_assets=0), 0).reconciliation.delta_percent_or_none
            == 0.0
        )

    @given(
        total_assets=st.one_of(st.just(0), st.integers(0, UINT256_MAX)),
        per_market=st.one_of(st.just(0), st.integers(0, UINT256_MAX)),
        underlying=st.integers(0, UINT256_MAX),
        stored=st.one_of(st.none(), st.integers(0, UINT256_MAX)),
        fee=st.one_of(st.none(), st.integers(0, UINT256_MAX)),
    )
    def test_percent_is_none_exactly_when_undefined(
        self,
        total_assets: int,
        per_market: int,
        underlying: int,
        stored: int | None,
        fee: int | None,
    ):
        # The accessor is None iff totalAssets is 0 and the reconciled sum is
        # not; otherwise it is |sum - totalAssets| / totalAssets * 100 (0 for
        # zero against zero), checked against exact rational arithmetic.
        state = State(
            total_assets=total_assets,
            underlying_balance_on_vault=underlying,
            stored_markets_total=stored,
            unrealized_management_fee=fee,
        )
        recon = validate(state, per_market).reconciliation
        percent = recon.delta_percent_or_none
        gap = recon.sum - total_assets
        if total_assets == 0:
            assert (percent is None) == (gap != 0)
            if gap == 0:
                assert percent == 0.0
        else:
            assert percent == pytest.approx(
                float(Fraction(abs(gap), total_assets) * 100), rel=1e-12
            )


class TestReadErc20Holdings:
    def _read(
        self, state: State, symbols: dict[str, str] | None = None
    ) -> Erc20Holdings:
        chain = _Chain()
        ctx = Web3Context(chain.rpc(), ChainId(1), cache=NullCache())
        market = _read_erc20_market(
            ctx,
            VAULT,
            balance_fuses=state.balance_fuses,
            market_substrates=state.market_substrates or {},
            market_balances=chain.market_balances,
            oracle=price_oracle_middleware(ctx, ORACLE),
        )
        assert chain.symbol_reads == 0
        return _erc20_holdings(
            _Asset(ASSET, state.asset_decimals, state.asset_price_usd),
            market,
            {TOKEN.lower(): "TKN"} if symbols is None else symbols,
        )

    def test_values_priced_tokens_in_the_underlying(self):
        erc20 = self._read(_erc20_state())
        assert [(t.symbol, t.balance, t.price_usd, t.note) for t in erc20.tokens] == [
            ("?", 5 * WAD, 1.0, "underlying asset"),
            ("TKN", 3 * WAD, 2.0, "$6.00 not reflected in totalAssets (stale cache)"),
            ("?", WAD, None, "in ERC20_VAULT_BALANCE"),
        ]
        assert (erc20.value_in_asset, erc20.value_usd) == (11 * WAD, 11.0)
        assert erc20.market_cached_value == 2 * WAD
        assert erc20.unpriced_tokens == (f"{OTHER.lower()} (?)",)

    def test_rounding_gap_to_the_cache_keeps_the_token_in_the_market(self):
        erc20 = _erc20_holdings(
            _Asset(ASSET, 18, ASSET_PRICE),
            _Erc20Market(
                ROUNDED_CACHE,
                (_TokenRead(TOKEN, 18, ROUNDED_BALANCE, ROUNDED_PRICE),),
            ),
            {},
        )
        assert erc20.tokens[0].note == "in ERC20_VAULT_BALANCE"

    def test_symbols_name_the_holdings(self):
        symbols = {a.lower(): a.lower()[-2:] for a in (ASSET, TOKEN, OTHER)}
        erc20 = self._read(_erc20_state(), symbols)
        assert [t.symbol for t in erc20.tokens] == ["a1", "b1", "b2"]
        assert self._read(_erc20_state(), {}).unpriced_tokens == (
            f"{OTHER.lower()} (?)",
        )

    def test_no_erc20_market(self):
        assert self._read(State()) == Erc20Holdings()

    def test_market_without_substrates_keeps_its_cached_value(self):
        erc20 = self._read(_erc20_state(market_substrates=None))
        assert erc20 == Erc20Holdings(market_cached_value=2 * WAD)


class TestSnapshotTokenMetadata:
    """`fetch_vault_data`'s optional token metadata. The vault, fee, queue,
    role and market pipelines (the underlying asset's symbol and decimals
    among them) are stubbed; the ERC20 market and the metadata batch run on
    the fake chain, whose code reads raise."""

    def _fetch(self, *, metadata: bool) -> tuple[_Chain, VaultData]:
        state = _erc20_state()
        chain = _Chain()
        ctx = Web3Context(chain.rpc(), ChainId(1), cache=NullCache())
        markets = _MarketReads(
            balance_fuses=state.balance_fuses,
            dependency_graph={},
            market_substrates=state.market_substrates,
            aave_pools={},
            comets={},
            market_balances=chain.market_balances,
        )
        vault_reads = _VaultReads(
            share_decimals=18,
            total_assets=state.total_assets,
            total_supply=state.total_assets,
            supply_cap=state.total_assets,
            asset=ASSET,
            access_manager=_addr("ac"),
            price_oracle=ORACLE,
            fuses=[FUSE],
            instant_fuses=[],
            vault_name="Vault",
            rewards_manager=None,
            asset_decimals=state.asset_decimals,
            underlying_balance_on_vault=state.underlying_balance_on_vault,
            asset_symbol="USDC",
            asset_price_usd=state.asset_price_usd,
            fuse_markets=None,
            unimplemented_getters=[],
            rewards_manager_balance=0,
        )
        oracle = price_oracle_middleware(ctx, ORACLE)
        with (
            patch.object(vault_data, "_block_timestamp", return_value=1),
            patch.object(
                vault_data, "_fetch_vault_reads", return_value=(vault_reads, oracle)
            ),
            patch.object(vault_data, "_fetch_fee_data", return_value=None),
            patch.object(
                vault_data, "_fetch_withdraw_manager", return_value=(None, None)
            ),
            patch.object(vault_data, "_fetch_role_accounts", return_value=None),
            patch.object(vault_data, "_fetch_market_reads", return_value=markets),
            patch.object(
                vault_data,
                "_fetch_hypercore_state",
                return_value=(None, []),
                autospec=True,
            ),
        ):
            data = vault_data.fetch_vault_data(
                ctx,
                VAULT,
                block=123,
                lending=False,
                metadata=metadata,
            )
        return chain, data

    def test_without_metadata_no_token_symbol_is_read(self):
        chain, data = self._fetch(metadata=False)

        assert chain.symbol_reads == 0
        assert (data.token_symbols, data.token_decimals) == ({}, {})
        assert [t.symbol for t in data.erc20.tokens] == ["?", "?", "?"]
        assert [t.decimals for t in data.erc20.tokens] == [18, 18, 18]
        assert data.erc20.value_in_asset == 11 * WAD
        assert data.asset_symbol == "USDC"

    def test_metadata_names_the_holdings_in_one_batch(self):
        chain, data = self._fetch(metadata=True)

        without, _ = self._fetch(metadata=False)
        assert chain.symbol_reads == 3
        assert len(chain.blocks) == len(without.blocks) + 1
        assert data.token_symbols == {
            ASSET.lower(): "",
            TOKEN.lower(): "TKN",
            OTHER.lower(): "",
        }
        assert [t.symbol for t in data.erc20.tokens] == ["?", "TKN", "?"]


@pytest.fixture(autouse=True)
def _no_fuse_whitelist(monkeypatch):
    # The whitelist check has its own tests (test_fuse_whitelist.py); here the
    # chain publishes none, so no registry download happens.
    monkeypatch.setattr(
        "ipor_fusion.validation.fuse_whitelist_for_chain", lambda _: None
    )


class TestValidateVault:
    def test_validates_the_snapshot_it_fetches(self):
        ctx = MagicMock()
        state = _erc20_state(
            block_number=123,
            market_balances={AAVE: 60 * WAD, ERC20_MARKET: 2 * WAD},
            erc20=Erc20Holdings(value_in_asset=11 * WAD),
        )
        with patch(
            "ipor_fusion.validation.fetch_vault_data", return_value=state
        ) as fetch:
            validation = validate_vault(ctx, VAULT, block=123)
            fetch.assert_called_once_with(
                ctx, VAULT, block=123, metadata=False, event_scans=False
            )
            validate_vault(ctx, VAULT, block=123, metadata=True)
            fetch.assert_called_with(
                ctx, VAULT, block=123, metadata=True, event_scans=False
            )

        assert validation.reconciliation.balance_fuses_total == 62 * WAD
        assert (validation.vault, validation.chain_id) == (VAULT, 1)
        assert (validation.block_number, validation.asset_symbol) == (123, "USDC")
        assert validation.erc20.value_in_asset == 11 * WAD


class TestFailedValidationInputs:
    """A validation input whose read fails is named in `failed_reads`, so
    validation warns instead of passing it as checked."""

    @staticmethod
    def _markets() -> _MarketReads:
        return _MarketReads(
            balance_fuses=[],
            dependency_graph={},
            market_substrates={},
            aave_pools={},
            comets={},
            market_balances={},
        )

    def test_a_failed_lending_health_read_is_recorded(self):
        with (
            patch.object(
                vault_data,
                "fetch_vault_lending_health",
                side_effect=RpcResponseError("rate limited", -32000),
            ),
            ThreadPoolExecutor() as pool,
        ):
            reads = vault_data._fetch_lending_reads(
                MagicMock(), pool, VAULT, self._markets()
            )
        assert reads.lending_health is None
        assert reads.failed == ["lending_health"]

    def test_a_read_lending_health_is_not_recorded(self):
        with (
            patch.object(
                vault_data,
                "fetch_vault_lending_health",
                return_value=VaultLendingHealth(markets=[]),
            ),
            ThreadPoolExecutor() as pool,
        ):
            reads = vault_data._fetch_lending_reads(
                MagicMock(), pool, VAULT, self._markets()
            )
        assert reads.failed == []

    def test_uncovered_substrates_reach_the_verdict(self):
        """A partly read Morpho breakdown and a discovery gap of the price
        check travel through the snapshot to incomplete_read warnings."""
        reads = _VaultReads(
            share_decimals=18,
            total_assets=100 * WAD,
            total_supply=100 * WAD,
            supply_cap=100 * WAD,
            asset=ASSET,
            access_manager=_addr("ac"),
            price_oracle=ORACLE,
            fuses=[],
            instant_fuses=[],
            vault_name="Vault",
            rewards_manager=None,
            asset_decimals=18,
            underlying_balance_on_vault=0,
            asset_symbol="USDC",
            asset_price_usd=1.0,
            fuse_markets=None,
            unimplemented_getters=[],
            rewards_manager_balance=0,
        )
        lending = vault_data._LendingReads(
            lending_health=VaultLendingHealth(markets=[]),
            morpho_unread=["Morpho position in market 0xcd"],
        )
        check = UnpriceableCheck(tokens=[], unread=["asset() of granted vault 0xee"])
        with (
            patch.object(vault_data, "_read_erc20_market", return_value=None),
            patch.object(
                vault_data, "fetch_unpriceable_priced_tokens", return_value=check
            ),
            patch.object(vault_data, "_fetch_breakdown_token_prices", return_value={}),
            ThreadPoolExecutor() as pool,
        ):
            derived = vault_data._derived_reads(
                MagicMock(),
                pool,
                VAULT,
                reads,
                MagicMock(),
                self._markets(),
                lending,
                metadata=False,
            )
        assert derived.failed == [
            "unpriceable_priced_tokens: Morpho position in market 0xcd",
            "unpriceable_priced_tokens: asset() of granted vault 0xee",
        ]
        validation = validate(State(failed_reads=derived.failed), 100 * WAD)
        incomplete = [f for f in validation.findings if f.check == "incomplete_read"]
        assert len(incomplete) == 2
        assert validation.verdict == "warning"


# Markets 40 and 50: substrates granting an executor a call on a token.
ASYNC = IporFusionMarkets.ASYNC_ACTION
EXTERNAL = IporFusionMarkets.EXTERNAL_STATE
TRANSFER = function_signature_to_4byte_selector("transfer(address,uint256)")
APPROVE = function_signature_to_4byte_selector("approve(address,uint256)")
TRANSFER_FROM = function_signature_to_4byte_selector(
    "transferFrom(address,address,uint256)"
)
SUBMIT = function_signature_to_4byte_selector("submit(uint256)")


def _external_target(selector: bytes, target: str = TOKEN, padding: int = 0) -> bytes:
    """``ExternalStateSubstrateLib.encodeTargetSubstrate``: selector above the
    address."""
    return b"\x02" + padding.to_bytes(7, "big") + selector + bytes.fromhex(target[2:])


def _async_target(selector: bytes, target: str = TOKEN, padding: int = 0) -> bytes:
    """``AsyncActionFuseLib`` ALLOWED_TARGETS: address above the selector."""
    return b"\x01" + padding.to_bytes(7, "big") + bytes.fromhex(target[2:]) + selector


def _free_recipient(
    market: MarketId,
    words: list[bytes],
    fuse_type: str | None = None,
    fuse_markets: dict[str, int] | None = None,
) -> list[str]:
    state = State(
        total_assets=0,
        market_substrates={market: words},
        fuse_markets={FUSE: market} if fuse_markets is None else fuse_markets,
    )
    check = None
    if fuse_type is not None:
        entry = WhitelistEntry(FUSE, FuseState.ACTIVE, 1, fuse_type, 0)
        check = FuseWhitelistCheck(ORACLE, {FUSE: entry}, {})
    validation = validate_vault_state(state, fuse_whitelist=check)
    return [f.message for f in validation.findings if f.check == "free_recipient"]


class TestFreeRecipient:
    @pytest.mark.parametrize(
        ("market", "word", "fuse_name"),
        [
            (EXTERNAL, _external_target(TRANSFER), "ExternalStateOperationFuse"),
            (ASYNC, _async_target(TRANSFER), "AsyncActionFuse"),
        ],
    )
    def test_a_token_move_grant_is_a_warning(self, market, word, fuse_name):
        state = State(
            total_assets=0,
            market_substrates={market: [word]},
            fuse_markets={FUSE: market},
        )
        finding = next(
            f
            for f in validate_vault_state(state).findings
            if f.check == "free_recipient"
        )
        assert finding.severity == "warning"
        assert f"transfer on {TOKEN.lower()}" in finding.message
        assert FUSE in finding.message
        assert fuse_name in finding.message

    def test_the_sdk_encoder_word_is_recognised(self):
        word = AsyncActionSubstrates.target(to_checksum_address(TOKEN), APPROVE)
        (message,) = _free_recipient(ASYNC, [word])
        assert "approve on" in message

    def test_one_finding_lists_every_grant(self):
        words = [_external_target(s) for s in (TRANSFER, APPROVE, TRANSFER_FROM)]
        (message,) = _free_recipient(EXTERNAL, [*words, words[0]])
        for move in ("transfer on", "approve on", "transferFrom on"):
            assert message.count(move) == 1

    @pytest.mark.parametrize(
        ("market", "word"),
        [
            (EXTERNAL, _external_target(SUBMIT)),
            (EXTERNAL, _external_target(TRANSFER, target="0x" + "00" * 20)),
            (EXTERNAL, _external_target(TRANSFER, padding=1)),
            (EXTERNAL, _async_target(TRANSFER)),
            (ASYNC, _async_target(SUBMIT)),
            (ASYNC, _external_target(TRANSFER)),
        ],
    )
    def test_other_words_are_silent(self, market, word):
        assert _free_recipient(market, [word]) == []

    def test_async_action_ignores_the_padding(self):
        assert _free_recipient(ASYNC, [_async_target(TRANSFER, padding=1)])

    @pytest.mark.parametrize("fuse_markets", [{}, {FUSE: ASYNC}])
    def test_silent_without_an_action_fuse_of_the_market(self, fuse_markets):
        words = [_external_target(TRANSFER)]
        assert _free_recipient(EXTERNAL, words, fuse_markets=fuse_markets) == []

    @pytest.mark.parametrize(
        "fuse_type",
        [
            "ExternalStateBalanceFuse",
            "ExternalStateRescueFuse",
            "ExternalStateUnpauseFuse",
        ],
    )
    def test_silent_when_the_fuse_never_calls_a_target(self, fuse_type):
        words = [_external_target(TRANSFER)]
        assert _free_recipient(EXTERNAL, words, fuse_type=fuse_type) == []

    @pytest.mark.parametrize("fuse_type", ["ExternalStateOperationFuse", ""])
    def test_reported_for_the_operation_fuse_and_an_unlisted_one(self, fuse_type):
        words = [_external_target(TRANSFER)]
        assert _free_recipient(EXTERNAL, words, fuse_type=fuse_type)


@pytest.mark.parametrize(
    ("fuse_type", "noted"),
    [
        ("ExternalStateOperationFuse", False),
        ("RWAOperationFuse", False),
        ("", True),
        (None, True),
    ],
)
def test_free_recipient_says_when_the_fuse_was_not_verified(fuse_type, noted):
    words = [_external_target(TRANSFER)]
    (message,) = _free_recipient(EXTERNAL, words, fuse_type=fuse_type)
    assert (f"not verified for {FUSE}" in message) is noted


def _granted_by_the_contract(market: MarketId, word: bytes) -> bool:
    """Whether the public fuse of ``market`` would run a token-moving call that
    ``word`` grants, written from the Solidity libraries on the word as an
    integer."""
    value = int.from_bytes(word, "big")
    moves = {int.from_bytes(s, "big") for s in (TRANSFER, APPROVE, TRANSFER_FROM)}
    if market == EXTERNAL:
        target, selector = value % 2**160, (value >> 160) % 2**32
        canonical = (2 << 248) | (selector << 160) | target
        return value == canonical and target != 0 and selector in moves
    target, selector = (value >> 32) % 2**160, value % 2**32
    return value >> 248 == 1 and target != 0 and selector in moves


_SELECTORS = st.one_of(
    st.sampled_from([TRANSFER, APPROVE, TRANSFER_FROM, SUBMIT]),
    st.binary(min_size=4, max_size=4),
)
_ADDRESSES = st.sampled_from([TOKEN, "0x" + "00" * 20, "0x" + "ff" * 20])
_PADDING = st.one_of(st.just(0), st.integers(1, 2**56 - 1))


@st.composite
def _words(draw) -> bytes:
    layout = draw(st.sampled_from([_external_target, _async_target]))
    word = layout(draw(_SELECTORS), draw(_ADDRESSES), draw(_PADDING))
    tag = draw(st.one_of(st.none(), st.integers(0, 255)))
    return word if tag is None else bytes([tag]) + word[1:]


@example(market=EXTERNAL, word=bytes(32))
@example(market=ASYNC, word=b"\xff" * 32)
@settings(max_examples=1000, derandomize=True)
@given(
    market=st.sampled_from([ASYNC, EXTERNAL]),
    word=st.one_of(_words(), st.binary(min_size=32, max_size=32)),
)
def test_free_recipient_iff_the_fuse_would_accept_the_grant(market, word) -> None:
    assert bool(_free_recipient(market, [word])) == _granted_by_the_contract(
        market, word
    )
