"""Lending health computation for Morpho Blue, Aave V3, Aave V4, Euler V2 and
Compound V3 markets.

Provides a unified view of LTV, liquidation thresholds, and health factors
for lending positions held by Plasma Vaults.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import partial

import requests
from eth_abi import decode
from eth_abi.exceptions import DecodingError
from eth_typing import ChecksumAddress
from eth_utils import function_signature_to_4byte_selector
from web3 import Web3
from web3.exceptions import (
    BadFunctionCallOutput,
    ContractLogicError,
    ProviderConnectionError,
    TimeExhausted,
    Web3RPCError,
)

from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.contract import Call
from ipor_fusion.core.multicall import Multicall3
from ipor_fusion.errors import EmptyCallResultError
from ipor_fusion.fuses.euler_v2 import (
    EulerV2SwapPoolSubstrate,
    decode_euler_v2_substrate,
)
from ipor_fusion.market_ids import IporFusionMarkets
from ipor_fusion.readers.aave_v3 import AaveV3Reader
from ipor_fusion.readers.aave_v4 import AaveV4OracleReader, AaveV4SpokeReader
from ipor_fusion.readers.compound_v3 import COMET_PRICE_SCALE, CompoundV3Reader
from ipor_fusion.readers.euler_v2 import (
    EULER_USD_UNIT_OF_ACCOUNT,
    EulerV2VaultReader,
)
from ipor_fusion.readers.morpho import (
    MorphoReader,
    morpho_blue_address,
    to_assets_up,
)
from ipor_fusion.redaction import redact_provider_urls
from ipor_fusion.substrates import decode_substrate, market_name
from ipor_fusion.types import (
    Amount,
    ChainId,
    MarketId,
    MorphoBlueMarketId,
    PlasmaVaultAddress,
    parse_morpho_market_id,
)

_logger = logging.getLogger(__name__)

# What a lending read can fail with that is about the chain, not the code:
# reverts, RPC and transport errors, a contract answering no or malformed data.
_READ_ERRORS = (
    ContractLogicError,
    Web3RPCError,
    TimeExhausted,
    BadFunctionCallOutput,
    ProviderConnectionError,
    requests.RequestException,
    EmptyCallResultError,
    DecodingError,
)

WAD = 10**18
RAY = 10**27
BPS = 10_000
ORACLE_PRICE_SCALE = 10**36

# Aave V3 Core Pool per chain — the Pool of market AAVE_V3 only. Aave V3 Prime
# and SparkLend run on their own Pools, so a market's Pool is read from its
# balance fuse (`AaveV3FuseReader.pool`); this map is only the fallback of
# `fetch_vault_lending_health` for callers that pass no `aave_pools`.
AAVE_V3_POOL: dict[ChainId, ChecksumAddress] = {
    ChainId(1): Web3.to_checksum_address(
        "0x87870Bca3F3fD6335C3F4ce8392D69350B4fA4E2"
    ),  # Ethereum
    ChainId(42161): Web3.to_checksum_address(
        "0x794a61358D6845594F94dc1DB02A252b5b4814aD"
    ),  # Arbitrum
    ChainId(8453): Web3.to_checksum_address(
        "0xA238Dd80C259a72e81d7e4664a9801593F98d1c5"
    ),  # Base
    ChainId(10): Web3.to_checksum_address(
        "0x794a61358D6845594F94dc1DB02A252b5b4814aD"
    ),  # Optimism
}

# Market IDs that represent Morpho Blue lending positions with collateral/debt.
# Flash loans (19), rewards (22), and liquidity-in-markets (41) are excluded:
# they share Morpho substrates but carry no persistent borrow risk.
MORPHO_MARKET_IDS = frozenset(
    {
        IporFusionMarkets.MORPHO,
    }
)

# Market IDs served by the generic Aave V3 fuses, SparkLend (an Aave V3 fork)
# included. Each market has its own Pool.
AAVE_V3_MARKET_IDS = frozenset(
    {
        IporFusionMarkets.AAVE_V3,
        IporFusionMarkets.AAVE_V3_LIDO,
        IporFusionMarkets.SPARK_LEND,
    }
)

# Market IDs served by the Aave V4 fuses. A substrate names its (Spoke, reserve),
# and health is account-level per Spoke.
AAVE_V4_MARKET_IDS = frozenset(
    {
        IporFusionMarkets.AAVE_V4,
    }
)

# Market IDs served by the Euler V2 fuses. Health is account-level per
# sub-account, read from the controller: the one borrowable vault it owes.
EULER_V2_MARKET_IDS = frozenset(
    {
        IporFusionMarkets.EULER_V2,
    }
)

# Market IDs served by the Compound V3 fuses. One Comet per market, read from its
# balance fuse. Health is account-level; a Comet account owing nothing has no
# liquidation risk and no row. The WETH Comet prices in ETH, not USD.
COMPOUND_V3_MARKET_IDS = frozenset(
    {
        IporFusionMarkets.COMPOUND_V3_USDC,
        IporFusionMarkets.COMPOUND_V3_USDT,
        IporFusionMarkets.COMPOUND_V3_WETH,
        IporFusionMarkets.COMPOUND_V3_INSTITUTIONAL_USDC,
    }
)

# Markets whose fuses can borrow but whose health has no reader yet. Their
# positions are listed as unreadable rather than left out: an unknown
# liquidation risk is not a healthy one. Dolomite counts only when a
# substrate grants borrowing.
UNSUPPORTED_BORROW_MARKET_IDS = frozenset(
    {
        IporFusionMarkets.MOONWELL,
        IporFusionMarkets.SILO_V2,
        IporFusionMarkets.EBISU,
        IporFusionMarkets.TERM_FINANCE,
        IporFusionMarkets.HYPERLEND,
        IporFusionMarkets.VENUS_CORE,
        IporFusionMarkets.LISTA_LENDING,
        IporFusionMarkets.LOTUS,
    }
)
_UNSUPPORTED_REASON = "no lending health reader for this market"


@dataclass(slots=True)
class LendingMarketHealth:
    """Health status of a single lending market position.

    `substrate_id` identifies the underlying market within the IPOR market_id:
    - Morpho: the morpho market id (`0x` + 64 lowercase hex) (one row per substrate).
    - Aave V3: None — Aave health is account-level, aggregated across reserves.
    - Aave V4: the Spoke address — account-level per Spoke, across its reserves.
    - Euler V2: the sub-account address — account-level, across its collaterals.
    - Compound V3: None — account-level on the market's Comet, across its collaterals.
    """

    protocol: str
    market_id: MarketId
    market_name: str
    current_ltv: float | None
    max_ltv: float
    health_factor: float | None
    total_collateral_usd: float | None
    total_debt_usd: float | None
    ltv_usage_percent: float | None
    substrate_id: str | None = None

    @property
    def is_warning(self) -> bool:
        if self.health_factor is None:
            return False
        return self.health_factor < 1.1

    @property
    def is_critical(self) -> bool:
        if self.health_factor is None:
            return False
        return self.health_factor <= 1.05


@dataclass(slots=True)
class UnreadableLendingMarket:
    """A lending position whose health could not be read: it is unknown, not
    healthy. ``substrate_id`` as in `LendingMarketHealth`."""

    protocol: str
    market_id: MarketId
    market_name: str
    reason: str
    substrate_id: str | None = None


@dataclass(frozen=True, slots=True)
class UnaccountedPoolDebt:
    """Debt of an EulerSwap pool's sub-account on one of the pool's borrow
    vaults that no eVault entry of the market names on that sub-account.
    EulerV2BalanceFuse reads the debt of named vaults only, so the market's
    balance, and the vault's NAV, leave this debt out. ``debt`` is raw, in
    the borrow vault's asset."""

    market_id: MarketId
    market_name: str
    sub_account: ChecksumAddress
    pool: ChecksumAddress
    borrow_vault: ChecksumAddress
    debt: Amount


@dataclass(slots=True)
class VaultLendingHealth:
    """Aggregated lending health for all lending markets in a vault.

    ``unreadable`` lists the positions whose reads failed; the health is
    complete only when it is empty."""

    markets: list[LendingMarketHealth]
    unreadable: list[UnreadableLendingMarket] = field(default_factory=list)
    unaccounted_debts: list[UnaccountedPoolDebt] = field(default_factory=list)

    @property
    def has_lending_positions(self) -> bool:
        return bool(self.markets or self.unreadable or self.unaccounted_debts)

    @property
    def is_complete(self) -> bool:
        return not self.unreadable

    @property
    def worst_ltv_usage(self) -> float | None:
        usages = [m.ltv_usage_percent for m in self.markets if m.ltv_usage_percent]
        return max(usages) if usages else None


def _reason(what: str, exc: Exception) -> str:
    """Why a read failed, for the unreadable entry and its finding."""
    _logger.debug(
        "lending %s read failed: %s: %s",
        what,
        type(exc).__name__,
        redact_provider_urls(str(exc)),
    )
    return f"{what} read failed: {type(exc).__name__}"


def _call_morpho_oracle_price(ctx: Web3Context, oracle_address: ChecksumAddress) -> int:
    """Call IOracle(oracle).price() -> uint256."""
    selector = function_signature_to_4byte_selector("price()")
    raw = ctx.call(oracle_address, selector)
    (price,) = decode(["uint256"], raw)
    return price


def _compute_morpho_market_health(
    ctx: Web3Context,
    reader: MorphoReader,
    morpho_market_id: MorphoBlueMarketId,
    vault_address: PlasmaVaultAddress,
    ipor_market_id: MarketId,
    market_name: str,
) -> LendingMarketHealth | UnreadableLendingMarket:
    """Compute LTV health for a single Morpho Blue market position."""
    batch = Multicall3(ctx).batch()
    position_read = batch.add(reader.position(morpho_market_id, vault_address))
    market_read = batch.add(reader.market(morpho_market_id))
    params_read = batch.add(reader.market_params(morpho_market_id))
    try:
        batch.run()
    except _READ_ERRORS as exc:
        return UnreadableLendingMarket(
            protocol="morpho",
            market_id=ipor_market_id,
            market_name=market_name,
            reason=_reason("market data", exc),
            substrate_id=morpho_market_id,
        )
    position, market, params = (
        position_read.value,
        market_read.value,
        params_read.value,
    )

    # No borrow = no liquidation risk
    if position.borrow_shares == 0:
        return LendingMarketHealth(
            protocol="morpho",
            market_id=ipor_market_id,
            market_name=market_name,
            current_ltv=0.0,
            max_ltv=params.lltv / WAD,
            health_factor=None,
            total_collateral_usd=None,
            total_debt_usd=None,
            ltv_usage_percent=0.0,
            substrate_id=morpho_market_id,
        )

    try:
        oracle_price = _call_morpho_oracle_price(ctx, params.oracle)
    except _READ_ERRORS as exc:
        return UnreadableLendingMarket(
            protocol="morpho",
            market_id=ipor_market_id,
            market_name=market_name,
            reason=_reason("oracle price", exc),
            substrate_id=morpho_market_id,
        )

    borrowed = to_assets_up(
        position.borrow_shares, market.total_borrow_assets, market.total_borrow_shares
    )

    # Morpho's own check sees a zero borrow limit here, so the position can be
    # liquidated: a known risk, of which only the LTV has no value.
    if position.collateral == 0 or oracle_price == 0:
        return LendingMarketHealth(
            protocol="morpho",
            market_id=ipor_market_id,
            market_name=market_name,
            current_ltv=None,
            max_ltv=params.lltv / WAD,
            health_factor=0.0,
            total_collateral_usd=None,
            total_debt_usd=None,
            ltv_usage_percent=None,
            substrate_id=morpho_market_id,
        )

    # collateral_value_in_loan = collateral * oracle_price / ORACLE_PRICE_SCALE
    # current_ltv = borrowed / collateral_value_in_loan
    #             = borrowed * ORACLE_PRICE_SCALE / (collateral * oracle_price)
    current_ltv_wad = (
        borrowed * ORACLE_PRICE_SCALE * WAD // (position.collateral * oracle_price)
    )
    current_ltv = current_ltv_wad / WAD
    max_ltv = params.lltv / WAD

    # health_factor = max_borrow / borrowed
    # Two floors, as in Morpho's _isHealthy.
    max_borrow = (
        position.collateral * oracle_price // ORACLE_PRICE_SCALE * params.lltv // WAD
    )
    health_factor = max_borrow / borrowed if borrowed > 0 else None

    ltv_usage = (current_ltv / max_ltv * 100) if max_ltv > 0 else None

    return LendingMarketHealth(
        protocol="morpho",
        market_id=ipor_market_id,
        market_name=market_name,
        current_ltv=round(current_ltv, 6),
        max_ltv=round(max_ltv, 6),
        health_factor=round(health_factor, 4) if health_factor is not None else None,
        total_collateral_usd=None,
        total_debt_usd=None,
        ltv_usage_percent=round(ltv_usage, 2) if ltv_usage is not None else None,
        substrate_id=morpho_market_id,
    )


def _compute_aave_market_health(
    ctx: Web3Context,
    reader: AaveV3Reader,
    vault_address: PlasmaVaultAddress,
    ipor_market_id: MarketId,
    market_name: str,
) -> LendingMarketHealth | UnreadableLendingMarket:
    """Compute LTV health for the vault's Aave V3 position."""
    try:
        data = reader.get_user_account_data(vault_address).call(ctx)
    except _READ_ERRORS as exc:
        return UnreadableLendingMarket(
            protocol="aave_v3",
            market_id=ipor_market_id,
            market_name=market_name,
            reason=_reason("account data", exc),
            substrate_id=None,
        )

    # No debt = no risk
    if data.total_debt_base == 0:
        max_ltv = data.ltv / 10000 if data.ltv > 0 else 0
        return LendingMarketHealth(
            protocol="aave_v3",
            market_id=ipor_market_id,
            market_name=market_name,
            current_ltv=0.0,
            max_ltv=round(max_ltv, 6),
            health_factor=None,
            total_collateral_usd=round(data.total_collateral_base / 1e8, 2),
            total_debt_usd=0.0,
            ltv_usage_percent=0.0,
        )

    # Aave returns ltv and liquidation_threshold in basis points (1 = 0.01%)
    # health_factor is in 1e18 (WAD)
    current_ltv = (
        data.total_debt_base / data.total_collateral_base
        if data.total_collateral_base > 0
        else 0
    )
    liq_threshold = data.current_liquidation_threshold / 10000
    health_factor = data.health_factor / WAD

    ltv_usage = (current_ltv / liq_threshold * 100) if liq_threshold > 0 else None

    return LendingMarketHealth(
        protocol="aave_v3",
        market_id=ipor_market_id,
        market_name=market_name,
        current_ltv=round(current_ltv, 6),
        max_ltv=round(liq_threshold, 6),
        health_factor=round(health_factor, 4),
        total_collateral_usd=round(data.total_collateral_base / 1e8, 2),
        total_debt_usd=round(data.total_debt_base / 1e8, 2),
        ltv_usage_percent=round(ltv_usage, 2) if ltv_usage is not None else None,
    )


def _compute_aave_v4_market_health(
    ctx: Web3Context,
    spoke: ChecksumAddress,
    vault_address: PlasmaVaultAddress,
    ipor_market_id: MarketId,
    market_name: str,
) -> LendingMarketHealth | UnreadableLendingMarket:
    """Compute LTV health for the vault's account on one Aave V4 Spoke."""
    reader = AaveV4SpokeReader(spoke)
    try:
        data = reader.get_user_account_data(vault_address).call(ctx)
        oracle_decimals = AaveV4OracleReader(reader.oracle().call(ctx)).decimals()
        value_scale = 10 ** (oracle_decimals.call(ctx) + 18)
    except _READ_ERRORS as exc:
        return UnreadableLendingMarket(
            protocol="aave_v4",
            market_id=ipor_market_id,
            market_name=market_name,
            reason=_reason("account data", exc),
            substrate_id=spoke,
        )

    max_ltv = data.avg_collateral_factor / WAD
    current_ltv: float | None
    health_factor: float | None
    # healthFactor is type(uint256).max while nothing is borrowed.
    if data.borrow_count == 0:
        current_ltv, health_factor = 0.0, None
    elif data.total_collateral_value == 0:
        current_ltv, health_factor = None, data.health_factor / WAD
    else:
        current_ltv = data.total_debt_value_ray / (data.total_collateral_value * RAY)
        health_factor = data.health_factor / WAD
    ltv_usage = (
        current_ltv / max_ltv * 100 if current_ltv is not None and max_ltv > 0 else None
    )

    return LendingMarketHealth(
        protocol="aave_v4",
        market_id=ipor_market_id,
        market_name=market_name,
        current_ltv=round(current_ltv, 6) if current_ltv is not None else None,
        max_ltv=round(max_ltv, 6),
        health_factor=round(health_factor, 4) if health_factor is not None else None,
        total_collateral_usd=round(data.total_collateral_value / value_scale, 2),
        total_debt_usd=round(data.total_debt_value_ray / RAY / value_scale, 2),
        ltv_usage_percent=round(ltv_usage, 2) if ltv_usage is not None else None,
        substrate_id=spoke,
    )


def _compute_compound_v3_market_health(
    ctx: Web3Context,
    comet: ChecksumAddress,
    vault_address: PlasmaVaultAddress,
    ipor_market_id: MarketId,
    market_name: str,
) -> LendingMarketHealth | UnreadableLendingMarket | None:
    """Compute LTV health for the vault's account on one Comet; None when it owes
    nothing. The health factor is the liquidation limit over the debt, so it falls
    to 1 where `Comet.isLiquidatable` turns true."""
    try:
        reader = CompoundV3Reader(comet)
        if reader.borrow_balance_of(vault_address).call(ctx) == 0:
            return None
        account = reader.read_account_value(ctx, vault_address)
    except _READ_ERRORS as exc:
        return UnreadableLendingMarket(
            protocol="compound_v3",
            market_id=ipor_market_id,
            market_name=market_name,
            reason=_reason("account value", exc),
        )
    # Dust that prices to nothing: the Comet rounds it the same way and cannot
    # liquidate it.
    if account.debt == 0:
        return None

    has_collateral = account.collateral > 0
    has_limit = account.liquidation_limit > 0
    current_ltv = account.debt / account.collateral if has_collateral else None
    max_ltv = account.liquidation_limit / account.collateral if has_collateral else 0.0
    # With no limit the health factor is 0, a known liquidation risk; only the usage
    # has no value.
    ltv_usage = account.debt / account.liquidation_limit * 100 if has_limit else None
    in_usd = ipor_market_id != IporFusionMarkets.COMPOUND_V3_WETH

    return LendingMarketHealth(
        protocol="compound_v3",
        market_id=ipor_market_id,
        market_name=market_name,
        current_ltv=round(current_ltv, 6) if current_ltv is not None else None,
        max_ltv=round(max_ltv, 6),
        health_factor=round(account.liquidation_limit / account.debt, 4),
        total_collateral_usd=(
            round(account.collateral / COMET_PRICE_SCALE, 2) if in_usd else None
        ),
        total_debt_usd=round(account.debt / COMET_PRICE_SCALE, 2) if in_usd else None,
        ltv_usage_percent=round(ltv_usage, 2) if ltv_usage is not None else None,
    )


@dataclass(frozen=True, slots=True)
class _EulerV2Account:
    """An EVC sub-account of the vault, the Euler vaults its ``canBorrow``
    entries name and the EulerSwap pools granted on it, whose borrow vaults
    `_resolve_pool_borrow_vaults` joins to them."""

    sub_account: ChecksumAddress
    borrow_vaults: tuple[ChecksumAddress, ...]
    pools: tuple[ChecksumAddress, ...] = ()
    # every vault an eVault entry names on this sub-account, whatever its flags:
    # the ones whose debt EulerV2BalanceFuse counts
    row_vaults: frozenset[ChecksumAddress] = frozenset()


_GET_STATIC_PARAMS_SELECTOR = function_signature_to_4byte_selector("getStaticParams()")


def _pool_borrow_vaults(
    value: tuple[str, str, str, str, str, str],
) -> tuple[ChecksumAddress, ...]:
    """``borrowVault0`` and ``borrowVault1`` of ``IEulerV2Swap.StaticParams``,
    zero (a supply-only pool) left out."""
    _, _, vault0, vault1, _, _ = value
    return tuple(
        Web3.to_checksum_address(v) for v in (vault0, vault1) if int(v, 16) != 0
    )


def _static_params_call(pool: ChecksumAddress) -> Call[tuple[ChecksumAddress, ...]]:
    return Call(
        to=pool,
        data=_GET_STATIC_PARAMS_SELECTOR,
        output_types=["(address,address,address,address,address,address)"],
        decoder=_pool_borrow_vaults,
    )


def undeployed(
    ctx: Web3Context, addresses: Iterable[ChecksumAddress]
) -> set[ChecksumAddress]:
    """The ``addresses`` with no code at the context's block; one ``eth_getCode``
    each, so callers ask only about the reads that failed."""
    return {
        address
        for address in addresses
        if not ctx.web3.eth.get_code(address, block_identifier=ctx.default_block)
    }


@dataclass(frozen=True, slots=True)
class _PoolDebt:
    """A borrow vault of a granted EulerSwap pool that no eVault entry names on
    the pool's sub-account, so its debt would go uncounted."""

    market_id: MarketId
    market_name: str
    sub_account: ChecksumAddress
    pool: ChecksumAddress
    borrow_vault: ChecksumAddress


def _read_static_params(
    ctx: Web3Context, pools: list[ChecksumAddress]
) -> dict[ChecksumAddress, tuple[ChecksumAddress, ...] | str | None]:
    """Each pool's borrow vaults; ``None`` for a pool with no code (it holds
    nothing); for an unreadable one, why. One batch, and a code probe only for
    a read that failed."""
    try:
        answers = Multicall3(ctx).try_aggregate([_static_params_call(p) for p in pools])
    except _READ_ERRORS as exc:
        return {p: _reason("getStaticParams()", exc) for p in pools}
    params: dict[ChecksumAddress, tuple[ChecksumAddress, ...] | str | None] = {}
    for pool, vaults in zip(pools, answers, strict=True):
        if vaults is not None:
            params[pool] = vaults
            continue
        try:
            deployed = not undeployed(ctx, [pool])
        except _READ_ERRORS as exc:
            params[pool] = _reason("getStaticParams() failed and its code", exc)
            continue
        params[pool] = "getStaticParams() failed" if deployed else None
    return params


def _resolve_pool_borrow_vaults(
    ctx: Web3Context, euler_v2: list[tuple[MarketId, str, _EulerV2Account]]
) -> tuple[
    list[tuple[MarketId, str, _EulerV2Account]],
    list[UnreadableLendingMarket],
    list[_PoolDebt],
]:
    """Each account with its pools' borrow vaults joined to the granted ones;
    the pools that could not be read, as unreadable entries beside the
    account's health, which its granted borrow vaults still give; and the pool
    borrow vaults no eVault entry names on the sub-account."""
    pools = list(dict.fromkeys(p for _, _, account in euler_v2 for p in account.pools))
    if not pools:
        return euler_v2, [], []
    params = _read_static_params(ctx, pools)
    resolved: list[tuple[MarketId, str, _EulerV2Account]] = []
    unreadable: list[UnreadableLendingMarket] = []
    unrowed: list[_PoolDebt] = []
    for mid, name, account in euler_v2:
        vaults = list(account.borrow_vaults)
        for pool in account.pools:
            pool_vaults = params[pool]
            if isinstance(pool_vaults, str):
                unreadable.append(
                    UnreadableLendingMarket(
                        protocol="euler_v2",
                        market_id=mid,
                        market_name=name,
                        reason=f"the borrow vaults of EulerSwap pool {pool}: "
                        f"{pool_vaults}; its debt is not read",
                        substrate_id=account.sub_account,
                    )
                )
                continue
            vaults += pool_vaults or ()
            unrowed += [
                _PoolDebt(mid, name, account.sub_account, pool, v)
                for v in pool_vaults or ()
                if v not in account.row_vaults
            ]
        resolved.append(
            (
                mid,
                name,
                _EulerV2Account(account.sub_account, tuple(dict.fromkeys(vaults))),
            )
        )
    return resolved, unreadable, unrowed


def _unaccounted_pool_debts(
    ctx: Web3Context, unrowed: list[_PoolDebt]
) -> tuple[list[UnaccountedPoolDebt], list[UnreadableLendingMarket]]:
    """The debt of each pool borrow vault no eVault entry names, when non-zero;
    a failed read is an unreadable entry."""
    if not unrowed:
        return [], []
    try:
        debts = Multicall3(ctx).aggregate(
            [EulerV2VaultReader(u.borrow_vault).debt_of(u.sub_account) for u in unrowed]
        )
    except _READ_ERRORS as exc:
        return [], [
            UnreadableLendingMarket(
                protocol="euler_v2",
                market_id=u.market_id,
                market_name=u.market_name,
                reason=_reason(
                    f"debt of EulerSwap pool {u.pool} on {u.borrow_vault}", exc
                ),
                substrate_id=u.sub_account,
            )
            for u in unrowed
        ]
    return [
        UnaccountedPoolDebt(
            market_id=u.market_id,
            market_name=u.market_name,
            sub_account=u.sub_account,
            pool=u.pool,
            borrow_vault=u.borrow_vault,
            debt=debt,
        )
        for u, debt in zip(unrowed, debts, strict=True)
        if debt > 0
    ], []


def _compute_euler_v2_account_health(
    ctx: Web3Context,
    account: _EulerV2Account,
    ipor_market_id: MarketId,
    market_name: str,
) -> LendingMarketHealth | UnreadableLendingMarket | None:
    """Compute LTV health for one Euler V2 sub-account; None when it owes nothing.

    Euler values each collateral at its liquidation LTV, so the market value
    is recovered by dividing that LTV back out.
    """
    sub_account = account.sub_account
    borrow_vaults = account.borrow_vaults
    multicall = Multicall3(ctx)
    try:
        debts = multicall.aggregate(
            [EulerV2VaultReader(v).debt_of(sub_account) for v in borrow_vaults]
        )
    except _READ_ERRORS as exc:
        return UnreadableLendingMarket(
            protocol="euler_v2",
            market_id=ipor_market_id,
            market_name=market_name,
            reason=_reason("debt", exc),
            substrate_id=sub_account,
        )
    # A sub-account has at most one controller: the only vault it can owe.
    controller = next(
        (v for v, d in zip(borrow_vaults, debts, strict=True) if d > 0),
        None,
    )
    if controller is None:
        return None

    reader = EulerV2VaultReader(controller)
    try:
        batch = multicall.batch()
        liquidity_read = batch.add(reader.account_liquidity_full(sub_account))
        unit_read = batch.add(reader.unit_of_account())
        batch.run()
        liquidity = liquidity_read.value
        liquidation_ltvs = multicall.aggregate(
            [reader.ltv_liquidation(c) for c in liquidity.collaterals]
        )
    except _READ_ERRORS as exc:
        return UnreadableLendingMarket(
            protocol="euler_v2",
            market_id=ipor_market_id,
            market_name=market_name,
            reason=_reason("account liquidity", exc),
            substrate_id=sub_account,
        )

    adjusted = sum(liquidity.risk_adjusted_collateral_values)
    collateral = sum(
        value * BPS // ltv
        for value, ltv in zip(
            liquidity.risk_adjusted_collateral_values, liquidation_ltvs, strict=True
        )
        if ltv > 0
    )
    liability = liquidity.liability_value
    # The vault owes, yet its oracle values that at nothing: no ratio means anything.
    if liability == 0:
        return UnreadableLendingMarket(
            protocol="euler_v2",
            market_id=ipor_market_id,
            market_name=market_name,
            reason="debt is valued at zero",
            substrate_id=sub_account,
        )
    current_ltv = liability / collateral if collateral > 0 else None
    max_ltv = adjusted / collateral if collateral > 0 else 0.0
    ltv_usage = liability / adjusted * 100 if adjusted > 0 else None
    # The USD unit of account prices in 18 decimals; other units are not USD.
    in_usd = unit_read.value == EULER_USD_UNIT_OF_ACCOUNT

    return LendingMarketHealth(
        protocol="euler_v2",
        market_id=ipor_market_id,
        market_name=market_name,
        current_ltv=round(current_ltv, 6) if current_ltv is not None else None,
        max_ltv=round(max_ltv, 6),
        health_factor=round(adjusted / liability, 4),
        total_collateral_usd=round(collateral / WAD, 2) if in_usd else None,
        total_debt_usd=round(liability / WAD, 2) if in_usd else None,
        ltv_usage_percent=round(ltv_usage, 2) if ltv_usage is not None else None,
        substrate_id=sub_account,
    )


def _euler_v2_borrow_accounts(
    substrates: list[bytes], vault: PlasmaVaultAddress
) -> list[_EulerV2Account]:
    """The vault's sub-accounts that may borrow, from its Euler V2 substrates:
    those with a ``canBorrow`` entry and those with an EulerSwap pool entry.

    The deploy fuse requires a ``canBorrow`` entry for each borrow vault of a
    pool, but a later grant replaces the whole list and may drop it while the
    pool keeps borrowing; the pool's own borrow vaults are read with its
    health."""
    borrow_vaults: dict[ChecksumAddress, dict[ChecksumAddress, None]] = {}
    row_vaults: dict[ChecksumAddress, set[ChecksumAddress]] = {}
    pools: dict[ChecksumAddress, dict[ChecksumAddress, None]] = {}
    for raw in substrates:
        substrate = decode_euler_v2_substrate(raw)
        sub_account = substrate.sub_account(vault)
        if isinstance(substrate, EulerV2SwapPoolSubstrate):
            pools.setdefault(sub_account, {})[substrate.pool] = None
            continue
        row_vaults.setdefault(sub_account, set()).add(substrate.euler_vault)
        if substrate.can_borrow:
            borrow_vaults.setdefault(sub_account, {})[substrate.euler_vault] = None
    return [
        _EulerV2Account(
            sub_account,
            tuple(borrow_vaults.get(sub_account, {})),
            tuple(pools.get(sub_account, {})),
            frozenset(row_vaults.get(sub_account, ())),
        )
        for sub_account in dict.fromkeys([*borrow_vaults, *pools])
    ]


def _dolomite_can_borrow(substrate: bytes) -> bool:
    """DolomiteFuseLib: asset<<96 | subAccountId<<88 | canBorrow<<80."""
    return bool(int.from_bytes(substrate, "big") >> 80 & 0x01)


def _can_borrow(market_id: MarketId, substrates: list[bytes]) -> bool:
    """Whether a market without a health reader may hold a borrow position."""
    if market_id in UNSUPPORTED_BORROW_MARKET_IDS:
        return True
    if market_id == IporFusionMarkets.DOLOMITE:
        return any(_dolomite_can_borrow(sub) for sub in substrates)
    return False


def _aave_v4_spokes(substrates: list[bytes]) -> list[ChecksumAddress]:
    """Unique Spokes named by Aave V4 reserve substrates, in grant order."""
    spokes: dict[ChecksumAddress, None] = {}
    for sub in substrates:
        info = decode_substrate(sub, market_id=IporFusionMarkets.AAVE_V4)
        if info.type_label == "AAVE_V4_RESERVE" and info.address:
            spokes[Web3.to_checksum_address(info.address)] = None
    return list(spokes)


@dataclass(slots=True)
class _LendingMarkets:
    morpho: list[tuple[MarketId, str, MorphoBlueMarketId]]
    aave_v3: list[tuple[MarketId, str, ChecksumAddress]]
    aave_v4: list[tuple[MarketId, str, ChecksumAddress]]
    euler_v2: list[tuple[MarketId, str, _EulerV2Account]]
    compound_v3: list[tuple[MarketId, str, ChecksumAddress]]
    unreadable: list[UnreadableLendingMarket]


def _collect_lending_markets(
    vault: PlasmaVaultAddress,
    balance_fuse_market_ids: list[MarketId],
    market_substrates: dict[MarketId, list[bytes]],
    aave_pools: dict[MarketId, ChecksumAddress],
    comets: dict[MarketId, ChecksumAddress],
) -> _LendingMarkets:
    """Pick the positions to read: Morpho substrates, Aave V3 markets with a Pool,
    the Spokes of Aave V4 markets, the borrowing Euler V2 sub-accounts and Compound
    V3 markets with a Comet. A market that may borrow but has no reader is listed
    as unreadable."""
    markets = _LendingMarkets(
        morpho=[], aave_v3=[], aave_v4=[], euler_v2=[], compound_v3=[], unreadable=[]
    )

    for mid in balance_fuse_market_ids:
        name = market_name(mid)
        substrates = market_substrates.get(mid, [])
        if mid in MORPHO_MARKET_IDS:
            markets.morpho.extend(
                (mid, name, parse_morpho_market_id(sub))
                for sub in substrates
                if len(sub) == 32
            )
        elif mid in AAVE_V3_MARKET_IDS:
            if aave_pool := aave_pools.get(mid):
                markets.aave_v3.append((mid, name, aave_pool))
            else:
                markets.unreadable.append(
                    UnreadableLendingMarket(
                        protocol="aave_v3",
                        market_id=mid,
                        market_name=name,
                        reason="the balance fuse's Aave V3 Pool could not be read",
                    )
                )
        elif mid in AAVE_V4_MARKET_IDS:
            markets.aave_v4.extend(
                (mid, name, spoke) for spoke in _aave_v4_spokes(substrates)
            )
        elif mid in EULER_V2_MARKET_IDS:
            markets.euler_v2.extend(
                (mid, name, account)
                for account in _euler_v2_borrow_accounts(substrates, vault)
            )
        elif mid in COMPOUND_V3_MARKET_IDS:
            if comet := comets.get(mid):
                markets.compound_v3.append((mid, name, comet))
            else:
                markets.unreadable.append(
                    UnreadableLendingMarket(
                        protocol="compound_v3",
                        market_id=mid,
                        market_name=name,
                        reason="the balance fuse names no Comet",
                    )
                )
        elif _can_borrow(mid, substrates):
            markets.unreadable.append(
                UnreadableLendingMarket(
                    protocol=name.lower(),
                    market_id=mid,
                    market_name=name,
                    reason=_UNSUPPORTED_REASON,
                )
            )

    return markets


def _health_reads(
    ctx: Web3Context, vault: PlasmaVaultAddress, markets: _LendingMarkets
) -> list[Callable[[], LendingMarketHealth | UnreadableLendingMarket | None]]:
    """One read per position; Aave V3 health is account-level per Pool, so each
    market reads its own."""
    reads: list[Callable[[], LendingMarketHealth | UnreadableLendingMarket | None]] = []
    if markets.morpho:
        morpho_reader = MorphoReader(morpho_blue_address(ctx.chain_id))
        reads += [
            partial(
                _compute_morpho_market_health,
                ctx,
                morpho_reader,
                morpho_mid,
                vault,
                mid,
                name,
            )
            for mid, name, morpho_mid in markets.morpho
        ]
    reads += [
        partial(_compute_aave_market_health, ctx, AaveV3Reader(pool), vault, mid, name)
        for mid, name, pool in markets.aave_v3
    ]
    reads += [
        partial(_compute_aave_v4_market_health, ctx, spoke, vault, mid, name)
        for mid, name, spoke in markets.aave_v4
    ]
    reads += [
        partial(_compute_euler_v2_account_health, ctx, account, mid, name)
        for mid, name, account in markets.euler_v2
    ]
    reads += [
        partial(_compute_compound_v3_market_health, ctx, comet, vault, mid, name)
        for mid, name, comet in markets.compound_v3
    ]
    return reads


def fetch_vault_lending_health(
    ctx: Web3Context,
    vault: PlasmaVaultAddress,
    *,
    balance_fuse_market_ids: list[MarketId],
    market_substrates: dict[MarketId, list[bytes]],
    aave_pools: dict[MarketId, ChecksumAddress] | None = None,
    comets: dict[MarketId, ChecksumAddress] | None = None,
) -> VaultLendingHealth:
    """Fetch lending health for all lending markets in a vault.

    Args:
        ctx: Web3 context for on-chain calls.
        vault: The Plasma Vault address.
        balance_fuse_market_ids: List of market IDs from balance fuses.
        market_substrates: Map of market_id -> list of raw substrate bytes.
            Morpho market ids, Aave V4 Spokes and Euler V2 sub-accounts are
            read from it.
        aave_pools: Map of Aave V3 market_id -> the Pool its balance fuse
            reads (`AaveV3FuseReader.pool`). An Aave V3 market without an
            entry is listed in ``unreadable``. Defaults to the chain's Core pool for AAVE_V3 only:
            the Pools of Aave V3 Prime and SparkLend are known only to their
            fuses.
        comets: Map of Compound V3 market_id -> the Comet its balance fuse reads
            (`CompoundV3FuseReader.comet`). A Compound V3 market without an entry
            is listed in ``unreadable``.
    """
    if aave_pools is None:
        core_pool = AAVE_V3_POOL.get(ctx.chain_id)
        aave_pools = {IporFusionMarkets.AAVE_V3: core_pool} if core_pool else {}

    markets = _collect_lending_markets(
        vault, balance_fuse_market_ids, market_substrates, aave_pools, comets or {}
    )

    markets.euler_v2, pool_unreadable, unrowed = _resolve_pool_borrow_vaults(
        ctx, markets.euler_v2
    )
    unaccounted, debt_unreadable = _unaccounted_pool_debts(ctx, unrowed)
    results: list[LendingMarketHealth] = []
    unreadable = [*markets.unreadable, *pool_unreadable, *debt_unreadable]

    with ThreadPoolExecutor() as pool:
        futures = [pool.submit(read) for read in _health_reads(ctx, vault, markets)]
        for fut in futures:
            result = fut.result()
            if result is None:
                continue
            if isinstance(result, UnreadableLendingMarket):
                unreadable.append(result)
            else:
                results.append(result)

    return VaultLendingHealth(
        markets=results, unreadable=unreadable, unaccounted_debts=unaccounted
    )
