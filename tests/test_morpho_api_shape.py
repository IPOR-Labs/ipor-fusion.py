"""The Morpho API answers with JSON of any shape: `fetch_market` trusts none of it.

Property: for a market answer with any one value replaced by any JSON or left
out, `fetch_market` either raises `MorphoApiError` or returns a snapshot whose
every number is what the answer states: a non-negative integer or a string of
decimal digits, decimals that a uint8 holds, a finite rate.
"""

from __future__ import annotations

import copy
import json
import math
from typing import cast
from unittest.mock import MagicMock, patch

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from ipor_fusion import MorphoApiError, fetch_market
from ipor_fusion.types import ChainId, parse_morpho_market_id

pytestmark = pytest.mark.filterwarnings("ignore::FutureWarning")

MARKET_ID = parse_morpho_market_id("0x" + "ab" * 32)
OTHER_MARKET_ID = "0x" + "cd" * 32
ADDRESS = "0x" + "11" * 20

_NAMED = {"market": {"marketId": MARKET_ID}}
_ASSET = {"address": ADDRESS, "symbol": "USDC", "decimals": 6}
_STATE = {
    "supplyAssets": "1000",
    "borrowAssets": 900,
    "liquidityAssets": 100,
    "utilization": 0.9,
    "supplyApy": 0.03,
    "borrowApy": 0.04,
    "fee": 0,
    "timestamp": 1_700_000_000,
}
_VAULT = {
    "address": ADDRESS,
    "symbol": "v",
    "name": "vault",
    "asset": {"symbol": "USDC", "decimals": 6},
    "state": {
        "totalAssets": "5000",
        "allocation": [{**_NAMED, "supplyAssets": "123", "supplyCap": 456}],
    },
    "allocators": [{"address": ADDRESS}],
    "publicAllocatorConfig": {
        "fee": "1",
        "admin": ADDRESS,
        "flowCaps": [{**_NAMED, "maxIn": "7", "maxOut": 8}],
    },
}
_MARKET = {
    "marketId": MARKET_ID,
    "lltv": "915000000000000000",
    "loanAsset": _ASSET,
    "collateralAsset": _ASSET,
    "oracle": {"address": ADDRESS},
    "irmAddress": ADDRESS,
    "state": _STATE,
    "supplyingVaults": [_VAULT],
}


def _paths(value: object, path: tuple[str | int, ...] = ()) -> list[tuple]:
    children: list[tuple[str | int, object]] = []
    if isinstance(value, dict):
        children = list(value.items())
    elif isinstance(value, list):
        children = list(enumerate(value))
    return [path] * bool(path) + [
        found for key, child in children for found in _paths(child, (*path, key))
    ]


_LEFT_OUT = object()


def _changed(path: tuple, value: object) -> dict:
    market = copy.deepcopy(_MARKET)
    parent = market
    for key in path[:-1]:
        parent = parent[key]
    if value is _LEFT_OUT:
        del parent[path[-1]]
    else:
        parent[path[-1]] = value
    return market


def _fetch(market: object):
    response = MagicMock()
    response.read.return_value = json.dumps({"data": {"marketById": market}}).encode()
    with patch("ipor_fusion.morpho_api.urlopen") as opened:
        opened.return_value.__enter__.return_value = response
        return fetch_market(MARKET_ID, ChainId(1))


def _stated(value: object) -> int:
    """The integer a JSON value states; anything else fails the test."""
    if isinstance(value, str):
        assert value.isascii() and value.isdigit(), value
        return int(value)
    assert type(value) is int and value >= 0, value
    return value


_JSON = st.recursive(
    st.one_of(
        st.none(),
        st.booleans(),
        st.integers(-(2**300), 2**300),
        st.floats(),
        st.text(max_size=8),
        st.sampled_from(
            ["", "0", "-1", "1.5", " 7", "1_0", "١", "9" * 5000, "nan", 255, 256]
        ),
        st.sampled_from([MARKET_ID, OTHER_MARKET_ID, ADDRESS]),
    ),
    lambda children: (
        st.lists(children, max_size=3)
        | st.dictionaries(st.text(max_size=8), children, max_size=3)
    ),
    max_leaves=6,
)


def test_the_unchanged_answer_is_read():
    market = _fetch(_MARKET)

    assert (market.supply_assets, market.lltv) == (1000, 915 * 10**15)
    (vault,) = market.vaults
    assert (vault.total_assets, vault.supply_assets, vault.supply_cap) == (
        5000,
        123,
        456,
    )


@settings(max_examples=600, derandomize=True, deadline=None)
@given(path=st.sampled_from(_paths(_MARKET)), value=_JSON | st.just(_LEFT_OUT))
@example(path=("marketId",), value=OTHER_MARKET_ID)
@example(path=("state",), value=None)
@example(path=("state", "supplyAssets"), value=_LEFT_OUT)
@example(path=("supplyingVaults", 0, "state"), value=_LEFT_OUT)
@example(path=("supplyingVaults", 0, "state", "allocation"), value=None)
@example(path=("lltv",), value=1.5)
@example(path=("lltv",), value=True)
@example(path=("lltv",), value=" 7")
@example(path=("state", "supplyAssets"), value=-1)
@example(path=("loanAsset", "decimals"), value=256)
@example(path=("state", "utilization"), value=float("nan"))
def test_any_answer_is_read_faithfully_or_refused(path: tuple, value: object):
    changed = _changed(path, value)
    try:
        market = _fetch(changed)
    except MorphoApiError:
        return

    state = cast(dict, changed["state"])
    for name, got in (
        ("supplyAssets", market.supply_assets),
        ("borrowAssets", market.borrow_assets),
        ("liquidityAssets", market.liquidity_assets),
        ("fee", market.fee_wad),
        ("timestamp", market.timestamp),
    ):
        assert got == _stated(state[name])
    assert market.market_id == MARKET_ID
    assert market.lltv == _stated(changed["lltv"])
    assert market.loan_decimals == _stated(changed["loanAsset"]["decimals"]) <= 255
    rates = (market.utilization, market.supply_apy, market.borrow_apy)
    assert all(math.isfinite(rate) for rate in rates)
    for vault, stated in zip(market.vaults, changed["supplyingVaults"], strict=True):
        assert 0 <= vault.asset_decimals <= 255
        assert vault.total_assets == _stated(stated["state"]["totalAssets"])
        # An allocation list that does not name the market is an allocation of 0.
        named = [
            a
            for a in stated["state"]["allocation"]
            if str((a.get("market") or {}).get("marketId")).lower() == MARKET_ID
        ]
        assert (vault.supply_assets, vault.supply_cap) == (
            (_stated(named[0]["supplyAssets"]), _stated(named[0]["supplyCap"]))
            if named
            else (0, 0)
        )
