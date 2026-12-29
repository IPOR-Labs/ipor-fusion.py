"""Known zero raw balances expose a positive stale ERC20 market cache."""

from dataclasses import replace

import pytest
from _validation import holding, validate
from hypothesis import example, given, settings
from hypothesis import strategies as st
from test_validation import (
    ASSET,
    ERC20_MARKET,
    OTHER,
    TOKEN,
    WAD,
    State,
    _substrate,
)

from ipor_fusion import Erc20Holdings
from ipor_fusion.cli.vault_health import _print_erc20_cache_divergence
from ipor_fusion.vault_erc20 import _Asset, _erc20_holdings, _Erc20Market, _TokenRead


def _zero_state() -> State:
    return State(market_substrates={ERC20_MARKET: [_substrate(TOKEN)]})


@settings(max_examples=100)
@example(cached=0, underlying=0, include_underlying=False)
@example(cached=1, underlying=0, include_underlying=False)
@example(cached=2**256 - 1, underlying=0, include_underlying=True)
@example(cached=WAD, underlying=WAD, include_underlying=False)
@given(
    cached=st.integers(0, 2**256 - 1),
    underlying=st.integers(0, 2**256 - 1),
    include_underlying=st.booleans(),
)
def test_known_zero_warns_exactly_when_cache_is_positive(
    cached: int, underlying: int, include_underlying: bool
) -> None:
    state = replace(_zero_state(), underlying_balance_on_vault=underlying)
    tokens = (holding(TOKEN),)
    if include_underlying:
        state.market_substrates = {ERC20_MARKET: [_substrate(ASSET), _substrate(TOKEN)]}
        tokens += (holding(ASSET, balance=underlying, price_usd=1.0),)
    erc20 = Erc20Holdings(
        tokens=tokens,
        value_in_asset=underlying if include_underlying else 0,
        market_cached_value=cached,
    )
    findings = validate(state, erc20=erc20).findings
    stale = [f for f in findings if f.check == "erc20_cache_stale"]
    assert bool(stale) == (cached > 0)
    assert all(f.severity == "warning" for f in stale)


@pytest.mark.parametrize(
    "missing",
    ["balance", "decimals", "price", "asset_price", "zero_asset_price", "substrates"],
)
def test_unknown_zero_does_not_claim_staleness(missing: str) -> None:
    state = _zero_state()
    token = holding(TOKEN, balance=WAD, price_usd=1.0)
    if missing == "balance":
        token = replace(token, balance=None)
    elif missing == "decimals":
        token = replace(token, decimals=None)
    elif missing == "price":
        token = replace(token, price_usd=None, usd_value=None)
    elif missing == "asset_price":
        state.asset_price_usd = None
    elif missing == "zero_asset_price":
        state.asset_price_usd = 0.0
    else:
        state.market_substrates = None
    erc20 = Erc20Holdings(tokens=(token,), market_cached_value=WAD)
    assert "erc20_cache_stale" not in {
        f.check for f in validate(state, erc20=erc20).findings
    }


def test_unpriced_zero_does_not_claim_staleness() -> None:
    erc20 = Erc20Holdings(market_cached_value=WAD, unpriced_tokens=(TOKEN,))
    checks = {f.check for f in validate(_zero_state(), erc20=erc20).findings}
    assert "erc20_cache_stale" not in checks
    assert "missing_price_feed" in checks


def test_empty_granted_substrates_have_a_known_zero_value() -> None:
    state = State(market_substrates={ERC20_MARKET: []})
    erc20 = Erc20Holdings(market_cached_value=WAD)
    assert "erc20_cache_stale" in {
        f.check for f in validate(state, erc20=erc20).findings
    }


def test_missing_granted_token_does_not_claim_staleness() -> None:
    erc20 = Erc20Holdings(market_cached_value=WAD)
    assert "erc20_cache_stale" not in {
        f.check for f in validate(_zero_state(), erc20=erc20).findings
    }


def test_nonzero_raw_balance_is_not_claimed_as_known_zero() -> None:
    erc20 = Erc20Holdings(
        tokens=(holding(TOKEN, balance=WAD, price_usd=0.0),),
        market_cached_value=WAD,
    )
    assert "erc20_cache_stale" not in {
        f.check for f in validate(_zero_state(), erc20=erc20).findings
    }


def test_rounded_underlying_does_not_hide_zero_non_underlying() -> None:
    state = replace(
        _zero_state(),
        underlying_balance_on_vault=WAD + 1,
        market_substrates={ERC20_MARKET: [_substrate(ASSET), _substrate(TOKEN)]},
    )
    erc20 = _erc20_holdings(
        _Asset(ASSET, 18, 1.0),
        _Erc20Market(
            WAD,
            (_TokenRead(ASSET, 18, WAD + 1, 1.0), _TokenRead(TOKEN, 18, 0, None)),
        ),
        {},
    )
    assert erc20.value_in_asset == WAD + 1
    assert "erc20_cache_stale" in {
        f.check for f in validate(state, erc20=erc20).findings
    }


def test_dust_is_not_claimed_as_known_zero() -> None:
    erc20 = Erc20Holdings(
        tokens=(holding(TOKEN, balance=1, price_usd=0.01),),
        market_cached_value=WAD,
    )
    assert "erc20_cache_stale" not in {
        f.check for f in validate(_zero_state(), erc20=erc20).findings
    }


def test_zero_balance_needs_no_decimals_or_prices() -> None:
    state = replace(_zero_state(), asset_price_usd=None)
    token = replace(holding(TOKEN), decimals=None)
    erc20 = Erc20Holdings(tokens=(token,), market_cached_value=WAD)
    assert "erc20_cache_stale" in {
        f.check for f in validate(state, erc20=erc20).findings
    }


def test_underlying_grant_needs_no_holding() -> None:
    state = State(market_substrates={ERC20_MARKET: [_substrate(ASSET)]})
    erc20 = Erc20Holdings(market_cached_value=WAD)
    assert "erc20_cache_stale" in {
        f.check for f in validate(state, erc20=erc20).findings
    }


_UNDERLYING = 5 * WAD
_DIRECT = 100 * WAD
_COMPLETE = {
    "zero_balance": _TokenRead(OTHER, 18, 0, None),
    "zero_balance_unread_decimals": _TokenRead(OTHER, None, 0, 1.0),
}
_PARTIAL = {
    "unread_balance": _TokenRead(OTHER, 18, None, 1.0),
    "unread_decimals": _TokenRead(OTHER, None, WAD, 1.0),
    "unpriced": _TokenRead(OTHER, 18, WAD, None),
}


def _holdings_with(other: _TokenRead, cached: int) -> Erc20Holdings:
    """The underlying, a priced token worth `_DIRECT` and ``other``."""
    return _erc20_holdings(
        _Asset(ASSET, 18, 1.0),
        _Erc20Market(
            cached,
            (
                _TokenRead(ASSET, 18, _UNDERLYING, 1.0),
                _TokenRead(TOKEN, 18, _DIRECT, 1.0),
                other,
            ),
        ),
        {},
    )


def _cache_cases() -> list[object]:
    """``(other read, cached value, warns)``: a complete sum warns on a gap either
    way, a partial one only when it already exceeds the cache."""
    cached_values = {
        "far_below_cache": (150, True, False),
        "within_tolerance_below_cache": (105, False, False),
        "within_tolerance_above_cache": (95, False, False),
        "at_tolerance_above_cache": (90, False, False),
        "beyond_tolerance_above_cache": (89, True, True),
        "no_cache": (0, True, True),
    }
    return [
        pytest.param(read, cached * WAD, warns, id=f"{kind}-{name}")
        for name, (cached, complete, partial) in cached_values.items()
        for reads, warns in ((_COMPLETE, complete), (_PARTIAL, partial))
        for kind, read in reads.items()
    ]


@pytest.mark.parametrize("other,cached,warns", _cache_cases())
def test_a_partial_sum_is_stale_only_above_the_cache(
    other: _TokenRead, cached: int, warns: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    state = State(
        underlying_balance_on_vault=_UNDERLYING,
        market_substrates={
            ERC20_MARKET: [_substrate(ASSET), _substrate(TOKEN), _substrate(OTHER)]
        },
    )
    erc20 = _holdings_with(other, cached)
    checks = {f.check for f in validate(state, erc20=erc20).findings}
    _print_erc20_cache_divergence(erc20, ASSET, 18)

    assert ("erc20_cache_stale" in checks) == warns
    text = capsys.readouterr().out
    expected = "likely stale cache" if cached == 0 else "significant divergence"
    assert (expected in text) == warns
    assert bool(text) == warns


_UNDERLYING_GRANTS = {
    "granted": _TokenRead(ASSET, 18, _UNDERLYING, 1.0),
    "not_granted": None,
    "granted_unpriced": _TokenRead(ASSET, 18, _UNDERLYING, None),
    "granted_unread_balance": _TokenRead(ASSET, 18, None, 1.0),
    "granted_unread_decimals": _TokenRead(ASSET, None, _UNDERLYING, 1.0),
}


def _underlying_case(
    underlying: _TokenRead | None, idle: int, non_underlying: int, cached: int
) -> tuple[State, Erc20Holdings]:
    reads = [_TokenRead(TOKEN, 18, non_underlying, 1.0)]
    substrates = [_substrate(TOKEN)]
    if underlying is not None:
        reads.append(underlying)
        substrates.append(_substrate(ASSET))
    state = State(
        underlying_balance_on_vault=idle,
        market_substrates={ERC20_MARKET: substrates},
    )
    erc20 = _erc20_holdings(
        _Asset(ASSET, 18, 1.0), _Erc20Market(cached, tuple(reads)), {}
    )
    return state, erc20


def _is_stale(state: State, erc20: Erc20Holdings) -> bool:
    findings = validate(state, erc20=erc20).findings
    return "erc20_cache_stale" in {f.check for f in findings}


@pytest.mark.parametrize(
    "cached,warns",
    [(100, False), (50, True), (150, True)],
    ids=["cache_equal", "cache_below", "cache_above"],
)
@pytest.mark.parametrize("grant", _UNDERLYING_GRANTS)
def test_the_cache_is_compared_with_the_non_underlying_tokens(
    grant: str, cached: int, warns: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    read = _UNDERLYING_GRANTS[grant]
    state, erc20 = _underlying_case(read, _UNDERLYING, _DIRECT, cached * WAD)
    _print_erc20_cache_divergence(erc20, ASSET, 18)

    assert _is_stale(state, erc20) == warns
    text = capsys.readouterr().out
    line = (
        f"  ERC20_VAULT_BALANCE cached={cached}.0, ERC20 direct=100.0 "
        "— significant divergence\n"
    )
    assert text == (line if warns else "")


@pytest.mark.parametrize(
    "grant", [name for name in _UNDERLYING_GRANTS if name != "not_granted"]
)
def test_an_unknown_underlying_does_not_hide_a_zero_non_underlying(grant: str) -> None:
    state, erc20 = _underlying_case(_UNDERLYING_GRANTS[grant], _UNDERLYING, 0, WAD)
    assert _is_stale(state, erc20)


_NON_UNDERLYING = 100 * WAD


@settings(max_examples=200)
@example(idle=0, cached=0, granted=True, non_underlying=0)
@example(idle=10**30, cached=0, granted=True, non_underlying=0)
@example(idle=10**30, cached=0, granted=False, non_underlying=0)
@example(idle=50 * WAD, cached=_NON_UNDERLYING, granted=False, non_underlying=100)
@given(
    idle=st.integers(0, 10**30),
    # Away from the 10% threshold, on both sides.
    cached=st.sampled_from([0, 50, 95, 100, 105, 150]).map(lambda n: n * WAD),
    granted=st.booleans(),
    non_underlying=st.sampled_from([0, 100]),
)
def test_the_verdict_does_not_depend_on_the_idle_underlying(
    idle: int, cached: int, granted: bool, non_underlying: int
) -> None:
    def verdict(balance: int) -> bool:
        read = _TokenRead(ASSET, 18, balance, 1.0) if granted else None
        return _is_stale(*_underlying_case(read, balance, non_underlying * WAD, cached))

    assert verdict(idle) == verdict(0)
