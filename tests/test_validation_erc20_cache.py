"""Known zero raw balances expose a positive stale ERC20 market cache."""

from dataclasses import replace

import pytest
from _validation import holding, validate
from hypothesis import example, given, settings
from hypothesis import strategies as st
from test_validation import ASSET, ERC20_MARKET, TOKEN, WAD, State, _substrate

from ipor_fusion import Erc20Holdings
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
    assert erc20.value_in_asset == WAD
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
