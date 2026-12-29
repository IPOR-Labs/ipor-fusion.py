"""A ``decimals`` word read from a contract scales amounts by ``10**decimals``,
computed exactly: a full uint256 word never finishes. A value that no uint8
holds is an undecodable answer, so an optional read of it is ``None``.
"""

from __future__ import annotations

from fractions import Fraction

import pytest
from _fake_rpc import FakeRpc
from eth_abi import encode
from eth_abi.exceptions import DecodingError
from eth_utils import function_signature_to_4byte_selector
from hypothesis import example, given
from hypothesis import strategies as st
from test_vault_info_fetched_golden import (
    ASSET,
    BLOCK,
    CHAIN,
    ORACLE,
    STORAGE,
    TIMESTAMP,
    VAULT,
    Answer,
    _addr,
)

from ipor_fusion import (
    ERC20,
    FileContractCache,
    NullCache,
    PlasmaVault,
    PriceOracleMiddleware,
    Web3Context,
    fetch_vault_data,
    resolve_token_decimals,
)
from ipor_fusion.cache import cache_key, cache_put
from ipor_fusion.core.oracle import price_oracle_middleware
from ipor_fusion.errors import ContractRevertError
from ipor_fusion.types import ChainId

_TOO_MANY = (256, 10**7, 10**8, 2**256 - 1)
_WORD = 2**256 - 1


def _uints(*values: int) -> bytes:
    return encode(["uint256"] * len(values), values)


def _ctx(overrides: dict[tuple[str, str], bytes], cache=None) -> Web3Context:
    """The golden chain with ``overrides``."""
    answers: dict[tuple[str, bytes], Answer] = {
        (to, function_signature_to_4byte_selector(signature)): answer
        for (to, signature), answer in {**CHAIN, **overrides}.items()
    }

    def handler(to: str, data: bytes) -> bytes:
        answer = answers.get((to, data[:4]))
        if answer is None:
            raise ContractRevertError("not implemented")
        return answer(data[4:]) if callable(answer) else answer

    rpc = FakeRpc(
        chain_id=1, block=BLOCK, timestamp=TIMESTAMP, handler=handler, storage=STORAGE
    )
    return Web3Context(rpc, ChainId(1), cache=cache or NullCache())


_DECIMALS_READS = {
    "erc20": (ERC20(ASSET).decimals(), lambda d: _uints(d)),
    "vault": (PlasmaVault(VAULT).decimals(), lambda d: _uints(d)),
    "price": (
        PriceOracleMiddleware(ORACLE).get_asset_price(ASSET),
        lambda d: _uints(10**8, d),
    ),
    "base_currency": (
        PriceOracleMiddleware(ORACLE).base_currency_decimals(),
        lambda d: _uints(d),
    ),
}


@pytest.mark.parametrize("decimals", _TOO_MANY)
@pytest.mark.parametrize("read", _DECIMALS_READS)
def test_decimals_past_a_uint8_are_undecodable(read, decimals):
    call, answer = _DECIMALS_READS[read]

    with pytest.raises(DecodingError, match="uint8"):
        call.decode(answer(decimals))


@pytest.mark.parametrize("read", _DECIMALS_READS)
def test_the_largest_uint8_decodes(read):
    call, answer = _DECIMALS_READS[read]
    assert call.decode(answer(255)) is not None


@given(amount=st.integers(0, _WORD), decimals=st.integers(0, 255))
@example(amount=0, decimals=0)
@example(amount=_WORD, decimals=0)
@example(amount=_WORD, decimals=255)
@example(amount=1, decimals=255)
def test_an_ordinary_price_reads_as_the_exact_quotient(amount, decimals):
    call = PriceOracleMiddleware(ORACLE).get_asset_price(ASSET)

    price = call.decode(_uints(amount, decimals))

    assert price.decimals == decimals
    assert price.readable() == float(Fraction(amount, 10**decimals))


@pytest.mark.parametrize("decimals", _TOO_MANY)
def test_a_price_with_impossible_decimals_is_an_unreadable_price(decimals):
    ctx = _ctx({(ORACLE, "getAssetPrice(address)"): _uints(10**8, decimals)})

    data = fetch_vault_data(ctx, VAULT, block=BLOCK)

    assert data.asset_price_usd is None


@pytest.mark.parametrize("decimals", _TOO_MANY)
def test_a_legacy_oracle_with_impossible_decimals_has_no_price(decimals):
    ctx = _ctx(
        {
            (ORACLE, "BASE_CURRENCY_DECIMALS()"): _uints(decimals),
            (ORACLE, "getAssetPrice(address)"): _uints(10**8),
        }
    )

    oracle = price_oracle_middleware(ctx, ORACLE)
    with pytest.raises(DecodingError):
        oracle.get_asset_price(ASSET).call(ctx)
    assert fetch_vault_data(ctx, VAULT, block=BLOCK).asset_price_usd is None


@pytest.mark.parametrize("decimals", _TOO_MANY)
@pytest.mark.parametrize(
    "read", ((ASSET, "decimals()"), (VAULT, "decimals()")), ids=("asset", "vault")
)
def test_impossible_decimals_of_a_required_read_end_it(read, decimals):
    ctx = _ctx({read: _uints(decimals)})

    with pytest.raises(DecodingError):
        fetch_vault_data(ctx, VAULT, block=BLOCK)


@pytest.mark.parametrize("decimals", _TOO_MANY)
def test_a_token_with_impossible_decimals_has_none(decimals):
    token = _addr("70ce")
    ctx = _ctx({(token, "decimals()"): _uints(decimals)})

    assert resolve_token_decimals(ctx, token.lower()) is None


@pytest.mark.parametrize("decimals", _TOO_MANY)
def test_cached_impossible_decimals_are_read_again(decimals, tmp_path):
    token = _addr("70ce")
    cache = FileContractCache(tmp_path / "cache.json")
    cache_put(cache, {cache_key(ChainId(1), token.lower(), "decimals"): str(decimals)})
    ctx = _ctx({(token, "decimals()"): _uints(6)}, cache=cache)

    assert resolve_token_decimals(ctx, token.lower()) == 6
