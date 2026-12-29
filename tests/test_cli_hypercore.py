"""`vault info` on a HyperCore vault: the text block and the fetch gating."""

from __future__ import annotations

from dataclasses import dataclass, replace
from unittest.mock import MagicMock, patch

import pytest
import requests
from _validation import validate
from eth_utils import to_checksum_address
from test_mcp_hypercore import BOUND, FUSE, PENDING, REWARDS_MANAGER, _state
from test_validation import State

from ipor_fusion.cli.vault_info_view import (
    _perp_leg_line,
    _print_hypercore,
)
from ipor_fusion.core.plasma_vault import BalanceFuse
from ipor_fusion.errors import ContractRevertError
from ipor_fusion.hypercore import (
    HyperCoreActionClass,
    HyperCoreNav,
    HyperCorePerpLeg,
    HyperCoreVaultState,
)
from ipor_fusion.types import Amount, Decimals, MarketId, Price
from ipor_fusion.vault_data import _fetch_hypercore_state

VAULT = to_checksum_address("0x41c46c328036fa7865d5cb15d531d7c5120f05c8")


def test_text_block_lists_nav_legs_markets_and_pending(capsys):
    _print_hypercore(MagicMock(hypercore=_state(pending=PENDING)))
    out = capsys.readouterr().out
    assert (
        out.startswith("HyperCore (HYPERCORE (55)):")
        or "HYPERCORE" in out.splitlines()[0]
    )
    assert "NAV: 0.008240 USD | balance fuse: 0.008240 USD (match)" in out
    assert "Spot token 0" in out and "824500 wei (8 dec)" in out
    assert "HIP-3 dex 1: -0.000005 USDC @ 1.0000 USD = -0.000005 USD" in out
    assert (
        "Perp market xyz:NVDA (asset 110002, dex 1, read index 10002): cap 15.00 USD"
        in out
    )
    assert (
        "Pending action: none (last TRANSFER #32 settled); L1 block 1168823034" in out
    )


IN_WINDOW = replace(PENDING, pending=True, settled=False)
SETTLED_NAV = _state(pending=None).nav.value_wad


@pytest.mark.parametrize(
    ("pending", "fuse_value", "matches", "verdict"),
    [
        (PENDING, SETTLED_NAV, True, "match"),
        (PENDING, 10**16, False, "MISMATCH"),
        (IN_WINDOW, 10**16, True, "pending, the value cached at enqueue"),
        (IN_WINDOW, SETTLED_NAV, False, "MISMATCH with the value cached at enqueue"),
        (None, SETTLED_NAV, True, "match"),
        (None, 10**16, None, "differs, pending state unknown"),
    ],
)
def test_the_balance_fuse_verdict_follows_the_pending_state(
    capsys, pending, fuse_value, matches, verdict
):
    state = replace(_state(pending=pending), balance_fuse_value_wad=fuse_value)
    assert state.nav_matches_balance_fuse is matches
    _print_hypercore(MagicMock(hypercore=state))
    assert f" USD ({verdict})\n" in capsys.readouterr().out


@pytest.mark.parametrize("pending", [None, PENDING, IN_WINDOW])
def test_an_unread_fuse_value_has_no_verdict(capsys, pending):
    state = replace(_state(pending=pending), balance_fuse_value_wad=None)
    assert state.nav_matches_balance_fuse is None
    _print_hypercore(MagicMock(hypercore=state))
    assert "| balance fuse: unavailable\n" in capsys.readouterr().out


def test_a_perp_leg_line_shows_amount_price_and_value():
    leg = HyperCorePerpLeg(1, 2_500_000, 2_499_500_000_000_000_000)
    price = Price(FUSE, Amount(99_980_000), Decimals(8))
    assert _perp_leg_line("HIP-3 dex 1", leg, price) == (
        "  HIP-3 dex 1: 2.500000 USDC @ 0.9998 USD = 2.499500 USD"
    )
    assert _perp_leg_line("HIP-3 dex 1", leg, None) == (
        "  HIP-3 dex 1: 2.500000 USDC @ unpriced"
    )


def test_text_block_without_a_reader_says_so(capsys):
    _print_hypercore(MagicMock(hypercore=_state(pending=None)))
    assert "Pending action: unknown" in capsys.readouterr().out
    _print_hypercore(MagicMock(hypercore=None))
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("pending", "line"),
    [
        (True, "Pending action: UNKNOWN_9 #32 (id 13) until"),
        (False, "Pending action: none (last UNKNOWN_9 #32 settled)"),
    ],
    ids=["pending", "settled"],
)
def test_text_block_names_an_unknown_action_class(capsys, pending, line):
    state = replace(
        PENDING,
        action_class=HyperCoreActionClass(9),
        pending=pending,
        settled=not pending,
    )
    _print_hypercore(MagicMock(hypercore=_state(pending=state)))
    assert line in capsys.readouterr().out


def test_text_block_shows_a_rewards_binding_only_while_pending(capsys):
    _print_hypercore(MagicMock(hypercore=_state(pending=BOUND)))
    assert (
        f"    Rewards binding: manager {REWARDS_MANAGER}, expected raw sum 2000000,"
        " vested sum 1900000"
    ) in capsys.readouterr().out
    # Settled but not yet cleared by a pre-hook: the record keeps its binding.
    settled = replace(BOUND, pending=False, settled=True)
    unbound = replace(PENDING, pending=True, settled=False)
    for state in (settled, PENDING, unbound):
        _print_hypercore(MagicMock(hypercore=_state(pending=state)))
        assert "Rewards binding" not in capsys.readouterr().out


def _markets(*fuses: BalanceFuse) -> MagicMock:
    return MagicMock(balance_fuses=list(fuses))


@patch("ipor_fusion.vault_data.read_hypercore_vault_state", autospec=True)
def test_fetch_only_on_hyperevm_with_a_hypercore_balance_fuse(read_state):
    ctx = MagicMock(chain_id=999)
    hypercore = BalanceFuse(MarketId(55), FUSE)
    assert _fetch_hypercore_state(
        MagicMock(chain_id=1), VAULT, _markets(hypercore)
    ) == (None, [])
    assert _fetch_hypercore_state(
        ctx, VAULT, _markets(BalanceFuse(MarketId(14), FUSE))
    ) == (None, [])
    read_state.assert_not_called()

    read_state.return_value = _state(pending=PENDING)
    assert _fetch_hypercore_state(ctx, VAULT, _markets(hypercore)) == (
        read_state.return_value,
        [],
    )
    read_state.assert_called_once_with(ctx, VAULT, FUSE)


@pytest.mark.parametrize(
    "error",
    [
        ValueError("unsupported HIP-3 perp dex bitmap 0x4"),
        ContractRevertError("HyperCorePrecompileFailed(0x809)"),
        requests.Timeout("no answer"),
        requests.ConnectionError("no answer"),
    ],
    ids=["value-error", "precompile-revert", "timeout", "connection-error"],
)
@patch("ipor_fusion.vault_data.read_hypercore_vault_state", autospec=True)
def test_an_unreadable_state_is_a_failed_read(read_state, error):
    read_state.side_effect = error
    hypercore = BalanceFuse(MarketId(55), FUSE)
    assert _fetch_hypercore_state(
        MagicMock(chain_id=999), VAULT, _markets(hypercore)
    ) == (None, [f"hypercore: {type(error).__name__}"])


@pytest.mark.parametrize(
    ("fuse_value", "pending", "failed"),
    [
        (None, PENDING, ["hypercore_balance_fuse"]),
        (1, None, ["hypercore_pending"]),
        (None, None, ["hypercore_balance_fuse", "hypercore_pending"]),
        (1, PENDING, []),
    ],
    ids=["fuse-value", "pending", "both", "complete"],
)
@patch("ipor_fusion.vault_data.read_hypercore_vault_state", autospec=True)
def test_each_unread_part_of_the_state_is_a_failed_read(
    read_state, fuse_value, pending, failed
):
    read_state.return_value = replace(
        _state(pending=pending), balance_fuse_value_wad=fuse_value
    )
    hypercore = BalanceFuse(MarketId(55), FUSE)
    state, reported = _fetch_hypercore_state(
        MagicMock(chain_id=999), VAULT, _markets(hypercore)
    )
    assert state is read_state.return_value
    assert reported == failed


@pytest.mark.parametrize(
    ("read", "impact"),
    [
        (
            "hypercore: ContractRevertError",
            "hypercore (ContractRevertError) could not be read: the HyperCore NAV "
            "was not valued or compared with its balance fuse",
        ),
        (
            "hypercore_balance_fuse",
            "hypercore_balance_fuse could not be read: the HyperCore NAV was not "
            "compared with what its balance fuse reports",
        ),
        (
            "hypercore_pending",
            "hypercore_pending could not be read: whether a HyperCore action is "
            "pending, and so whether the balance fuse reports a cached value, is "
            "unknown",
        ),
    ],
)
def test_a_failed_hypercore_read_warns_instead_of_a_silent_ok(read, impact):
    state = State(failed_reads=[read])
    assert [
        (f.check, f.severity, f.message)
        for f in validate(state, 100 * 10**18).findings
        if f.check == "incomplete_read"
    ] == [("incomplete_read", "warning", f"WARNING — {impact}")]


@dataclass
class HyperCoreSnapshot(State):
    """A validation snapshot that carries the HyperCore market state."""

    hypercore: HyperCoreVaultState | None = None


NAV_WAD = _state(pending=None).nav.value_wad
CACHED_WAD = PENDING.cached_value_wad


def _nav_findings(fuse_value: int | None, pending: object) -> list[tuple[str, str]]:
    hypercore = replace(_state(pending=pending), balance_fuse_value_wad=fuse_value)
    snapshot = HyperCoreSnapshot(hypercore=hypercore)
    return [
        (f.severity, f.message)
        for f in validate(snapshot, 100 * 10**18).findings
        if f.check == "hypercore_nav"
    ]


@pytest.mark.parametrize(
    ("pending", "fuse_value", "severity", "source"),
    [
        (PENDING, NAV_WAD, "ok", "the live NAV"),
        (PENDING, NAV_WAD + 1, "warning", "the live NAV"),
        (
            replace(PENDING, pending=True, settled=False),
            CACHED_WAD,
            "ok",
            "the value cached at enqueue",
        ),
        (
            replace(PENDING, pending=True, settled=False),
            NAV_WAD,
            "warning",
            "the value cached at enqueue",
        ),
    ],
    ids=["settled-match", "settled-mismatch", "pending-cached", "pending-live"],
)
def test_the_balance_fuse_is_compared_with_what_it_should_report(
    pending, fuse_value, severity, source
):
    ((found, message),) = _nav_findings(fuse_value, pending)
    assert found == severity
    assert f"vs {source} " in message
    assert (severity == "warning") is message.startswith("WARNING — ")
    if severity == "warning":
        assert (
            f"(fuse - expected = {fuse_value - (CACHED_WAD if pending.pending else NAV_WAD)} wad)"
            in message
        )


@pytest.mark.parametrize(
    ("fuse_value", "pending"),
    [(None, PENDING), (NAV_WAD, None)],
    ids=["fuse-value-unread", "pending-unread"],
)
def test_nothing_is_compared_without_both_sides(fuse_value, pending):
    assert _nav_findings(fuse_value, pending) == []


def test_each_grant_that_authorizes_no_order_is_a_warning():
    hypercore = replace(
        _state(pending=PENDING), unsupported_perp_assets=(10_000, 100_000_000)
    )
    found = [
        (f.severity, f.message)
        for f in validate(HyperCoreSnapshot(hypercore=hypercore), 100 * 10**18).findings
        if f.check == "hypercore_perp_unsupported"
    ]
    assert found == [
        (
            "warning",
            f"WARNING — PerpMarket grant of asset {asset}: neither a native nor a "
            "HIP-3 perp asset, so the grant authorizes no order",
        )
        for asset in (10_000, 100_000_000)
    ]


def test_a_snapshot_without_hypercore_gets_no_check():
    assert not [
        f
        for f in validate(State(), 100 * 10**18).findings
        if f.check in ("hypercore_nav", "hypercore_perp_uncounted")
    ]


GRANTED_NAV = _state(pending=None).nav
UNCOUNTED = (
    "WARNING — HyperCore perp equity {} USDC is left out of the HyperCore NAV "
    "and totalAssets: the vault has no SpotToken(0) grant to price it"
)


def _perp(native: int, *hip3: int) -> dict[str, object]:
    return {
        "native_perp": HyperCorePerpLeg(0, native, 0),
        "hip3": tuple(HyperCorePerpLeg(i + 1, v, 0) for i, v in enumerate(hip3)),
    }


def _hypercore_checks(
    nav: HyperCoreNav, fuse_value: int | None, pending: object
) -> list[tuple[str, str, str]]:
    hypercore = replace(
        _state(pending=pending), nav=nav, balance_fuse_value_wad=fuse_value
    )
    snapshot = HyperCoreSnapshot(hypercore=hypercore)
    return [
        (f.check, f.severity, f.message)
        for f in validate(snapshot, 100 * 10**18).findings
        if f.check in ("hypercore_nav", "hypercore_perp_uncounted")
    ]


@pytest.mark.parametrize(
    ("nav", "amount"),
    [
        (replace(GRANTED_NAV, spot=(), **_perp(7_000_000, -5)), "6.999995"),
        (replace(GRANTED_NAV, spot=(), **_perp(0, -5)), "-0.000005"),
        (
            replace(
                GRANTED_NAV,
                spot=(replace(GRANTED_NAV.spot[0], total=0, value_wad=0),),
                **_perp(7_000_000),
            ),
            None,
        ),
        (
            replace(
                GRANTED_NAV,
                spot=(replace(GRANTED_NAV.spot[0], token_index=1),),
                **_perp(7_000_000),
            ),
            "7.000000",
        ),
        (replace(GRANTED_NAV, spot=(), **_perp(5, -5)), None),
        (
            replace(
                GRANTED_NAV,
                core_user_exists=False,
                spot=(),
                native_perp=None,
                hip3=(),
                perp_price=None,
                value_wad=0,
            ),
            None,
        ),
    ],
    ids=[
        "no-grant-gain",
        "no-grant-loss",
        "grant-at-zero",
        "other-token-only",
        "cancelling",
        "no-core",
    ],
)
def test_perp_equity_without_a_spot_token_0_grant_is_flagged(nav, amount):
    found = [
        (severity, message)
        for check, severity, message in _hypercore_checks(nav, nav.value_wad, PENDING)
        if check == "hypercore_perp_uncounted"
    ]
    expected = [] if amount is None else [("warning", UNCOUNTED.format(amount))]
    assert found == expected


def test_uncounted_perp_equity_is_flagged_without_the_nav_comparison():
    nav = replace(GRANTED_NAV, spot=(), **_perp(7_000_000))
    assert _hypercore_checks(nav, None, None) == [
        ("hypercore_perp_uncounted", "warning", UNCOUNTED.format("7.000000"))
    ]
