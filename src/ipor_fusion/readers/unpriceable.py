"""Tokens a balance fuse prices via the PriceOracleMiddleware that it cannot price.

A balance fuse that prices a token through the vault's PriceOracleMiddleware
reverts when ``getAssetPrice`` reverts. That blocks the market: its
``updateMarketsBalances`` and every ``execute`` touching it revert, and its
booked balance freezes. The tokens are derived from granted substrates, not
from current positions, so latent exposure is reported before a position
triggers it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from eth_typing import ChecksumAddress
from eth_utils import function_signature_to_4byte_selector, to_checksum_address

from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.contract import Call
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.core.oracle import PriceOracleMiddleware, price_oracle_middleware
from ipor_fusion.core.plasma_vault import BalanceFuse
from ipor_fusion.fuses.euler_v2 import (
    EulerV2Substrate,
    EulerV2SwapPoolSubstrate,
    decode_euler_v2_substrate,
)
from ipor_fusion.market_ids import IporFusionMarkets
from ipor_fusion.readers.lending_health import AAVE_V3_MARKET_IDS, undeployed
from ipor_fusion.readers.morpho import MorphoPositionBreakdown
from ipor_fusion.substrates import decode_substrate
from ipor_fusion.types import MarketId

_ZERO = to_checksum_address("0x" + "00" * 20)

_ASSET_SELECTOR = function_signature_to_4byte_selector("asset()")
_GET_SILOS_SELECTOR = function_signature_to_4byte_selector("getSilos()")
_GET_ASSETS_SELECTOR = function_signature_to_4byte_selector("getAssets()")
# PUSH4 getPriceOracle(): AaveV3BalanceFuse resolves Aave's own oracle through
# the PoolAddressesProvider; AaveV3WithPriceOracleMiddlewareBalanceFuse never
# does. Both expose the same public getters, so bytecode is the only on-chain
# discriminator.
_PUSH4_GET_PRICE_ORACLE = b"\x63" + function_signature_to_4byte_selector(
    "getPriceOracle()"
)

_ERC4626_MARKET_IDS = frozenset(
    range(IporFusionMarkets.ERC4626_0001, IporFusionMarkets.ERC4626_0020 + 1)
)


@dataclass(frozen=True)
class MiddlewarePricedToken:
    """A token the balance fuse of ``market_id`` prices via the middleware.

    ``via`` says how the token derives from a granted substrate.
    ``zero_balance_reverts`` is True when the fuse prices it before any
    balance check, so a missing price reverts ``balanceOf()`` with no
    position; otherwise only a non-zero position does, and third parties can
    create one (a transfer, or a deposit on the vault's behalf).
    ``position_open`` says whether the vault holds a non-zero amount of the
    token in that position now; ``None`` when it was not read.
    ``morpho_collateral`` marks a Morpho collateral token, which
    MorphoOnlyLiquidityBalanceFuse never prices.
    ``price_source`` is the middleware's explicit source for the token, set
    on flagged tokens only; ``None`` means none (or unreadable).
    """

    market_id: MarketId
    token: ChecksumAddress
    via: str
    zero_balance_reverts: bool
    position_open: bool | None = None
    morpho_collateral: bool = False
    price_source: ChecksumAddress | None = None


def _address_call(to: ChecksumAddress, selector: bytes) -> Call[ChecksumAddress]:
    return Call(
        to=to,
        data=selector,
        output_types=["address"],
        decoder=to_checksum_address,
    )


def _silos(silos: tuple[str, str]) -> list[ChecksumAddress]:
    return [to_checksum_address(silo) for silo in silos]


def _silos_call(config: ChecksumAddress) -> Call[list[ChecksumAddress]]:
    return _pair_call(config, _GET_SILOS_SELECTOR)


def _substrate_addresses(
    market_id: MarketId, subs: list[bytes]
) -> list[ChecksumAddress]:
    """The address the balance fuse takes from each word, zero skipped.

    The fuses of these markets drop the bits ``decode_substrate`` rejects as
    noncanonical (``bytes32ToAddress``; DolomiteBalanceFuse takes the top 20
    bytes), so such a word is still priced. Hyperlend words are typed and its
    valuation skips the malformed ones.
    """
    addresses = []
    for sub in subs:
        if market_id == IporFusionMarkets.HYPERLEND:
            address = decode_substrate(sub, market_id).address
        else:
            raw = sub[:20] if market_id == IporFusionMarkets.DOLOMITE else sub[-20:]
            address = f"0x{raw.hex()}"
        if address and int(address, 16):
            addresses.append(to_checksum_address(address))
    return addresses


def _pair_call(to: ChecksumAddress, selector: bytes) -> Call[list[ChecksumAddress]]:
    return Call(
        to=to,
        data=selector,
        output_types=["address", "address"],
        decoder=_silos,
    )


def _euler_vaults(subs: list[bytes]) -> list[ChecksumAddress]:
    """The vaults of the Euler vault entries; pool entries are read by
    `_swap_pool_tokens`."""
    return [
        substrate.euler_vault
        for substrate in map(decode_euler_v2_substrate, subs)
        if isinstance(substrate, EulerV2Substrate) and substrate.euler_vault != _ZERO
    ]


def _swap_pool_tokens(
    ctx: Web3Context,
    market_substrates: dict[MarketId, list[bytes]],
    unread: list[str],
) -> list[MiddlewarePricedToken]:
    """Both ``getAssets()`` of every granted EulerSwap pool with code.

    EulerV2BalanceFuse prices them through the middleware only for a pool on a
    sub-account that keeps an eVault entry, whose ``eulerAccount`` is that
    sub-account, whose operator the EVC authorizes and which has not expired.
    All of that can change after this block, so every deployed pool is
    checked. A pool with no code is valued at 0 and never priced; one whose
    ``getAssets()`` fails though it has code is named in ``unread``.
    """
    pools = list(
        dict.fromkeys(
            substrate.pool
            for substrate in map(
                decode_euler_v2_substrate,
                market_substrates.get(IporFusionMarkets.EULER_V2, []),
            )
            if isinstance(substrate, EulerV2SwapPoolSubstrate)
            and substrate.pool != _ZERO
        )
    )
    if not pools:
        return []
    pairs = Multicall3(ctx).try_aggregate(
        [_pair_call(pool, _GET_ASSETS_SELECTOR) for pool in pools]
    )
    no_code = undeployed(
        ctx, [pool for pool, assets in zip(pools, pairs, strict=True) if assets is None]
    )
    unread += [
        f"getAssets() of granted EulerSwap pool {pool}"
        for pool, assets in zip(pools, pairs, strict=True)
        if assets is None and pool not in no_code
    ]
    return [
        MiddlewarePricedToken(
            IporFusionMarkets.EULER_V2,
            asset,
            f"getAssets() of granted EulerSwap pool {pool}",
            zero_balance_reverts=False,
        )
        for pool, assets in zip(pools, pairs, strict=True)
        for asset in assets or ()
        if asset != _ZERO
    ]


def _without_repeats(
    tokens: list[MiddlewarePricedToken], extra: list[MiddlewarePricedToken]
) -> list[MiddlewarePricedToken]:
    """``extra`` minus the tokens ``tokens`` already checks in the same market."""
    seen = {(t.market_id, t.token) for t in tokens}
    kept: list[MiddlewarePricedToken] = []
    for token in extra:
        if (token.market_id, token.token) not in seen:
            seen.add((token.market_id, token.token))
            kept.append(token)
    return kept


def _plain_tokens(
    market_substrates: dict[MarketId, list[bytes]], underlying: ChecksumAddress
) -> list[MiddlewarePricedToken]:
    """Substrates that are the priced token itself (no reads needed)."""
    tokens = [
        MiddlewarePricedToken(
            IporFusionMarkets.ERC20_VAULT_BALANCE,
            token,
            "granted ERC20 substrate",
            zero_balance_reverts=True,
        )
        for token in _substrate_addresses(
            IporFusionMarkets.ERC20_VAULT_BALANCE,
            market_substrates.get(IporFusionMarkets.ERC20_VAULT_BALANCE, []),
        )
        if token != underlying
    ]
    tokens += [
        MiddlewarePricedToken(
            IporFusionMarkets.DOLOMITE,
            token,
            "granted Dolomite asset substrate",
            zero_balance_reverts=False,
        )
        for token in _substrate_addresses(
            IporFusionMarkets.DOLOMITE,
            market_substrates.get(IporFusionMarkets.DOLOMITE, []),
        )
    ]
    # Hyperlend prices an asset only when the vault has a position in it, and
    # a third party can open one (a transfer of an aToken, a supply on behalf).
    # MaxLtv words carry no address and are skipped by the decoder.
    tokens += [
        MiddlewarePricedToken(
            IporFusionMarkets.HYPERLEND,
            token,
            "granted Hyperlend asset substrate",
            zero_balance_reverts=False,
        )
        for token in _substrate_addresses(
            IporFusionMarkets.HYPERLEND,
            market_substrates.get(IporFusionMarkets.HYPERLEND, []),
        )
    ]
    return tokens


def _loan_leg_open(pb: MorphoPositionBreakdown) -> bool | None:
    """The balance fuse prices the loan token only for supply minus borrow.
    Both legs non-zero and equal here may still differ at the fuse's accrual,
    so that case is unknown."""
    if pb.supply_assets == pb.borrow_assets:
        return None if pb.supply_assets else False
    return True


def _morpho_tokens(
    morpho_positions: dict[MarketId, list[MorphoPositionBreakdown]] | None,
) -> list[MiddlewarePricedToken]:
    """Loan and collateral tokens of every whitelisted Morpho market.

    ``supply`` and ``supplyCollateral`` are permissionless in ``onBehalf``.
    """
    return [
        MiddlewarePricedToken(
            market_id,
            token,
            f"{leg} token of Morpho market {pb.market_id}",
            zero_balance_reverts=False,
            position_open=position_open,
            morpho_collateral=leg == "collateral",
        )
        for market_id, breakdowns in (morpho_positions or {}).items()
        for pb in breakdowns
        for leg, token, position_open in (
            ("loan", pb.loan_token, _loan_leg_open(pb)),
            ("collateral", pb.collateral_token, pb.collateral > 0),
        )
        if token != _ZERO
    ]


@dataclass(frozen=True)
class UnpriceableCheck:
    """`fetch_unpriceable_priced_tokens`: the flagged ``tokens``, and in
    ``unread`` the granted substrates whose priced token could not be found
    (a reverting ``asset()`` or ``getSilos()``): the check is complete only
    when it is empty."""

    tokens: list[MiddlewarePricedToken]
    unread: list[str] = field(default_factory=list)


def _vault_asset_tokens(
    ctx: Web3Context,
    market_substrates: dict[MarketId, list[bytes]],
    unread: list[str],
) -> list[MiddlewarePricedToken]:
    """``asset()`` of granted ERC4626 vaults (Euler V2, generic ERC4626) and
    of both silos of every granted Silo Config. All three fuses price it
    before reading the balance."""
    vaults: list[tuple[MarketId, ChecksumAddress, str]] = []
    configs: list[ChecksumAddress] = []
    for market_id, subs in market_substrates.items():
        if market_id == IporFusionMarkets.EULER_V2:
            vaults += [
                (market_id, v, f"asset() of granted Euler vault {v}")
                for v in _euler_vaults(subs)
            ]
        elif market_id in _ERC4626_MARKET_IDS:
            vaults += [
                (market_id, v, f"asset() of granted ERC4626 vault {v}")
                for v in _substrate_addresses(market_id, subs)
            ]
        elif market_id == IporFusionMarkets.SILO_V2:
            configs += _substrate_addresses(market_id, subs)

    multicall = Multicall3(ctx)
    if configs:
        silo_pairs = multicall.try_aggregate([_silos_call(c) for c in configs])
        unread += [
            f"getSilos() of granted Silo Config {config}"
            for config, silos in zip(configs, silo_pairs, strict=True)
            if silos is None
        ]
        vaults += [
            (
                IporFusionMarkets.SILO_V2,
                silo,
                f"asset() of silo {silo} of granted Silo Config {config}",
            )
            for config, silos in zip(configs, silo_pairs, strict=True)
            for silo in silos or ()
            if silo != _ZERO
        ]
    if not vaults:
        return []
    assets = multicall.try_aggregate(
        [_address_call(vault, _ASSET_SELECTOR) for _, vault, _ in vaults]
    )
    unread += [
        via for (_, _, via), asset in zip(vaults, assets, strict=True) if asset is None
    ]
    return [
        MiddlewarePricedToken(
            market_id,
            asset,
            via,
            zero_balance_reverts=True,
        )
        for (market_id, _, via), asset in zip(vaults, assets, strict=True)
        if asset is not None and asset != _ZERO
    ]


def _aave_v3_middleware_tokens(
    ctx: Web3Context,
    balance_fuses: list[BalanceFuse],
    market_substrates: dict[MarketId, list[bytes]],
) -> list[MiddlewarePricedToken]:
    """Granted assets of Aave V3 markets whose balance fuse is the
    middleware-priced variant; it prices every asset before reading it."""
    tokens = []
    for bf in balance_fuses:
        if bf.market_id not in AAVE_V3_MARKET_IDS:
            continue
        code = bytes(
            ctx.web3.eth.get_code(
                to_checksum_address(bf.fuse), block_identifier=ctx.default_block
            )
        )
        if not code or _PUSH4_GET_PRICE_ORACLE in code:
            continue
        tokens += [
            MiddlewarePricedToken(
                bf.market_id,
                asset,
                "granted asset (middleware-priced Aave V3 balance fuse)",
                zero_balance_reverts=True,
            )
            for asset in _substrate_addresses(
                bf.market_id, market_substrates.get(bf.market_id, [])
            )
        ]
    return tokens


def _unpriceable(
    ctx: Web3Context, oracle: PriceOracleMiddleware, tokens: Iterable[ChecksumAddress]
) -> dict[ChecksumAddress, ChecksumAddress | None]:
    """Tokens whose ``getAssetPrice`` reverts, mapped to their explicit
    price source (``None`` when there is none).

    The revert is the signal, not a zero source: on Ethereum the middleware
    falls back to the Chainlink Feed Registry and a PriceOracleMiddlewareManager
    falls through to the global middleware, while a configured source can
    still revert (``UnexpectedPriceResult``). A failed sub-call in a
    successful Multicall3 batch is a deterministic revert at that block; a
    transport failure raises instead of flagging.
    """
    batch = Multicall3(ctx).batch()
    reads = [
        (
            token,
            batch.try_add(oracle.get_source_of_asset_price(token)),
            batch.try_add(oracle.get_asset_price(token)),
        )
        for token in sorted(set(tokens))
    ]
    batch.run()
    return {
        token: source.value if source.value != _ZERO else None
        for token, source, price in reads
        if price.value is None
    }


def fetch_unpriceable_priced_tokens(
    ctx: Web3Context,
    *,
    price_oracle: ChecksumAddress,
    underlying: ChecksumAddress,
    balance_fuses: list[BalanceFuse],
    market_substrates: dict[MarketId, list[bytes]],
    morpho_positions: dict[MarketId, list[MorphoPositionBreakdown]] | None,
) -> UnpriceableCheck:
    """Every middleware-priced token of a granted substrate the middleware
    cannot price, in market order, and the substrates whose token could not
    be found. ``morpho_positions`` must hold every Morpho substrate: a
    position left out is a token left unchecked."""
    unread: list[str] = []
    priced = [
        *_plain_tokens(market_substrates, to_checksum_address(underlying)),
        *_morpho_tokens(morpho_positions),
        *_vault_asset_tokens(ctx, market_substrates, unread),
        *_aave_v3_middleware_tokens(ctx, balance_fuses, market_substrates),
    ]
    priced += _without_repeats(
        priced, _swap_pool_tokens(ctx, market_substrates, unread)
    )
    if not priced:
        return UnpriceableCheck(tokens=[], unread=unread)
    oracle = price_oracle_middleware(ctx, to_checksum_address(price_oracle))
    unpriceable = _unpriceable(ctx, oracle, (p.token for p in priced))
    flagged = {
        (p.market_id, p.token, p.via): replace(p, price_source=unpriceable[p.token])
        for p in priced
        if p.token in unpriceable
    }
    return UnpriceableCheck(
        tokens=[flagged[key] for key in sorted(flagged)], unread=unread
    )
