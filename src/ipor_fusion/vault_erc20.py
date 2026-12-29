"""The vault's ERC20_VAULT_BALANCE tokens read directly: balance, decimals and
middleware price per token, valued in the underlying asset. Part of the
`VaultData` snapshot; validation compares it with the market's cached value."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction

from eth_typing import ChecksumAddress, HexAddress
from eth_utils import to_checksum_address

from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.erc20 import ERC20
from ipor_fusion.core.multicall import BatchValue, Multicall3
from ipor_fusion.core.oracle import PriceOracleMiddleware
from ipor_fusion.core.plasma_vault import BalanceFuse
from ipor_fusion.market_ids import IporFusionMarkets
from ipor_fusion.substrates import decode_substrate
from ipor_fusion.types import Amount, Decimals, MarketId, PlasmaVaultAddress, Price

# The cached value is written at an earlier price and the live one is rounded,
# so the two never match exactly; a gap within this share of the live value is
# not staleness.
ERC20_CACHE_TOLERANCE = 0.1


def cache_lags_value(usd_value: float, cached_usd: float) -> bool:
    """Whether a live USD value exceeds the market's cached value beyond tolerance."""
    return usd_value - cached_usd > ERC20_CACHE_TOLERANCE * usd_value


@dataclass(frozen=True)
class Erc20Holding:
    """A token of the ERC20_VAULT_BALANCE market as held by the vault.

    ``decimals`` and ``balance`` are ``None`` when the token could not be read;
    ``symbol`` is ``"?"`` when it is unknown (unreadable, or the snapshot was
    fetched with ``metadata=False``); ``note`` says how the holding relates to
    the market's cached value.
    """

    address: HexAddress
    symbol: str
    decimals: Decimals | None
    balance: Amount | None
    price_usd: float | None
    usd_value: float | None
    note: str


@dataclass(frozen=True)
class Erc20Holdings:
    """The vault's ERC20_VAULT_BALANCE tokens read directly.

    ``value_in_asset`` and ``value_usd`` sum the priced tokens, underlying
    included; ``market_cached_value`` is the market's cached
    ``totalAssetsInMarket``. ``unpriced_tokens`` lists ``"<address> (<symbol>)"``
    for held tokens that could not be valued.
    """

    tokens: tuple[Erc20Holding, ...] = ()
    value_in_asset: Amount = Amount(0)
    value_usd: float = 0.0
    market_cached_value: Amount = Amount(0)
    unpriced_tokens: tuple[str, ...] = ()


def diverging_non_underlying(erc20: Erc20Holdings, asset: str) -> Amount | None:
    """The value of the tokens other than the underlying ``asset``, when the
    market's cached value is out of line with it; ``None`` otherwise.

    The ERC20 balance fuse leaves the underlying out, so it is taken out of
    ``value_in_asset`` where it is counted there. With another held token unread
    or unpriced the value is only a lower bound, so only one above the cache
    counts."""
    underlying = asset.lower()
    counted = 0
    partial = any(
        not entry.lower().startswith(underlying) for entry in erc20.unpriced_tokens
    )
    for token in erc20.tokens:
        if token.address.lower() != underlying:
            partial = partial or token.balance is None
            partial = partial or (token.decimals is None and token.balance != 0)
        elif None not in (token.balance, token.decimals, token.price_usd):
            counted += token.balance or 0
    value = erc20.value_in_asset - counted
    if value <= 0:
        return None
    gap = value - erc20.market_cached_value
    if (gap if partial else abs(gap)) / value <= ERC20_CACHE_TOLERANCE:
        return None
    return Amount(value)


@dataclass(frozen=True)
class _Asset:
    address: ChecksumAddress
    decimals: Decimals
    price_usd: float | None


@dataclass(frozen=True)
class _TokenRead:
    address: HexAddress
    decimals: Decimals | None
    balance: Amount | None
    price_usd: float | None


@dataclass(frozen=True)
class _Erc20Market:
    """The ERC20_VAULT_BALANCE market's cached value and its tokens' reads."""

    cached_value: Amount
    reads: tuple[_TokenRead, ...] = ()


def _read_erc20_market(
    ctx: Web3Context,
    vault: PlasmaVaultAddress,
    *,
    balance_fuses: Sequence[BalanceFuse],
    market_substrates: Mapping[MarketId, Sequence[bytes]],
    market_balances: Mapping[MarketId, Amount],
    oracle: PriceOracleMiddleware,
) -> _Erc20Market | None:
    """``None`` when the vault has no ERC20_VAULT_BALANCE market. Reads no
    token symbols: they come from the snapshot's metadata."""
    erc20_market = next(
        (
            bf.market_id
            for bf in balance_fuses
            if bf.market_id == IporFusionMarkets.ERC20_VAULT_BALANCE
        ),
        None,
    )
    if erc20_market is None:
        return None
    cached_value = market_balances[erc20_market]
    addresses = [
        sub_info.address
        for sub in market_substrates.get(erc20_market, [])
        if (sub_info := decode_substrate(sub, market_id=erc20_market)).address
    ]
    if not addresses:
        return _Erc20Market(cached_value)
    return _Erc20Market(cached_value, _read_tokens(ctx, vault, oracle, addresses))


def _erc20_holdings(
    asset: _Asset, market: _Erc20Market | None, symbols: Mapping[HexAddress, str]
) -> Erc20Holdings:
    """The market's tokens valued in ``asset``, named by ``symbols`` (lowercase
    address keys; a missing or empty symbol is ``"?"``)."""
    if market is None:
        return Erc20Holdings()
    return _value_tokens(asset, market.reads, market.cached_value, symbols)


def _read_tokens(
    ctx: Web3Context,
    vault: PlasmaVaultAddress,
    oracle: PriceOracleMiddleware,
    addresses: list[HexAddress],
) -> tuple[_TokenRead, ...]:
    """Every token's decimals, the vault's balance and the middleware price in
    one Multicall3 batch (a read that fails is ``None``)."""
    batch = Multicall3(ctx).batch()
    pending: list[
        tuple[
            HexAddress,
            BatchValue[Decimals | None],
            BatchValue[Amount | None],
            BatchValue[Price | None],
        ]
    ] = []
    for address in addresses:
        checksum = to_checksum_address(address)
        token = ERC20(checksum)
        pending.append(
            (
                address,
                batch.try_add(token.decimals()),
                batch.try_add(token.balance_of(vault)),
                batch.try_add(oracle.get_asset_price(checksum)),
            )
        )
    batch.run()
    return tuple(
        _TokenRead(
            address=address,
            decimals=decimals.value,
            balance=balance.value,
            price_usd=price.value.readable() if price.value else None,
        )
        for address, decimals, balance, price in pending
    )


def _value_tokens(
    asset: _Asset,
    reads: Sequence[_TokenRead],
    cached_value: Amount,
    symbols: Mapping[HexAddress, str],
) -> Erc20Holdings:
    value_in_asset = 0
    value_usd = 0.0
    unpriced: list[str] = []
    for read in reads:
        if read.decimals is None or read.balance is None:
            continue
        if read.price_usd is not None and asset.price_usd:
            token_usd = (read.balance / 10**read.decimals) * read.price_usd
            value_usd += token_usd
            # The underlying is worth its balance: a float round trip would leave
            # a residue once it is taken out of the sum again.
            value_in_asset += (
                read.balance
                if read.address.lower() == asset.address.lower()
                else _in_asset_units(token_usd, asset.price_usd, asset)
            )
        elif read.balance > 0:
            unpriced.append(f"{read.address} ({_symbol(symbols, read)})")

    cached_usd = (
        (cached_value / 10**asset.decimals) * asset.price_usd
        if asset.price_usd
        else None
    )
    return Erc20Holdings(
        tokens=tuple(
            _holding(asset, read, _symbol(symbols, read), cached_usd) for read in reads
        ),
        value_in_asset=Amount(value_in_asset),
        value_usd=value_usd,
        market_cached_value=cached_value,
        unpriced_tokens=tuple(unpriced),
    )


def _in_asset_units(token_usd: float, asset_price: float, asset: _Asset) -> int:
    """``token_usd`` in the asset's raw units, in floats; exact where the units
    of an asset of many decimals are past what a float holds."""
    try:
        return int(token_usd / asset_price * 10**asset.decimals)
    except OverflowError:
        exact = Fraction(token_usd) / Fraction(asset_price)
        return int(exact * 10**asset.decimals)


def _symbol(symbols: Mapping[HexAddress, str], read: _TokenRead) -> str:
    return symbols.get(read.address) or "?"


def _holding(
    asset: _Asset, read: _TokenRead, symbol: str, cached_usd: float | None
) -> Erc20Holding:
    if read.decimals is None or read.balance is None:
        return Erc20Holding(
            read.address, symbol, read.decimals, read.balance, None, None, ""
        )
    amount = read.balance / 10**read.decimals
    usd_value = amount * read.price_usd if read.price_usd else None
    if read.address.lower() == asset.address.lower():
        note = "underlying asset"
    elif read.balance == 0:
        note = "in ERC20_VAULT_BALANCE, balance=0"
    elif (
        read.price_usd
        and cached_usd is not None
        and cache_lags_value(amount * read.price_usd, cached_usd)
    ):
        note = (
            f"${amount * read.price_usd:,.2f} not reflected in totalAssets "
            f"(stale cache)"
        )
    else:
        note = "in ERC20_VAULT_BALANCE"
    return Erc20Holding(
        read.address,
        symbol,
        read.decimals,
        read.balance,
        read.price_usd,
        usd_value,
        note,
    )
