"""Plasma Vault validation at one block: health findings, the totalAssets
reconciliation, ERC20 holdings and lending health, with an overall verdict.

`validate_vault` fetches the snapshot, checks the vault's fuses against the
chain's Fuse Whitelist and validates both. A caller that already holds a
snapshot (the ``fusion vault info`` command) passes it to
`validate_vault_state`, which reads nothing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Protocol, TypeVar, runtime_checkable

from eth_typing import ChecksumAddress
from eth_utils import function_signature_to_4byte_selector

from ipor_fusion.core.block_witness import (
    BlockWitness,
    inconsistent_block_message,
    witness_log,
)
from ipor_fusion.core.context import Web3Context, witness_batches
from ipor_fusion.core.plasma_vault import BalanceFuse
from ipor_fusion.dependency_graph import (
    erc20_balance_tracks_non_underlying,
    find_markets_missing_erc20_dependency,
    find_orphan_fuse_markets,
)
from ipor_fusion.fuse_whitelist import (
    FUSE_WHITELIST_READ_ERRORS,
    FuseWhitelistCheck,
    check_fuses,
    fuse_whitelist_for_chain,
    fuse_whitelist_issues,
)
from ipor_fusion.fuses.hypercore import USDC_TOKEN_INDEX
from ipor_fusion.market_ids import IporFusionMarkets
from ipor_fusion.readers.hypercore import (
    USD6_DECIMALS,
    WAD_DECIMALS,
    HyperCoreNav,
    HyperCoreVaultState,
    format_fixed,
)
from ipor_fusion.readers.lending_health import VaultLendingHealth
from ipor_fusion.substrates import decode_substrate, format_market_label
from ipor_fusion.types import (
    Amount,
    ChainId,
    Decimals,
    FuseAddress,
    MarketId,
    PlasmaVaultAddress,
    Shares,
    Timestamp,
)
from ipor_fusion.types import Check as Check
from ipor_fusion.types import Severity as Severity
from ipor_fusion.types import Verdict as Verdict
from ipor_fusion.vault_data import (
    GET_MARKET_SUBSTRATES,
    GET_PRICE_ORACLE_MIDDLEWARE,
    GET_TOTAL_SUPPLY_CAP,
    fetch_vault_data,
)
from ipor_fusion.vault_erc20 import Erc20Holding as Erc20Holding
from ipor_fusion.vault_erc20 import Erc20Holdings as Erc20Holdings
from ipor_fusion.vault_erc20 import (
    cache_lags_value,
    diverging_non_underlying,
)

T = TypeVar("T")

_UNIMPLEMENTED_GETTER_IMPACT = {
    GET_MARKET_SUBSTRATES: (
        "substrates are unavailable, so substrate-based checks (ERC20 "
        "coverage, lending positions, unpriceable tokens) were skipped"
    ),
    GET_TOTAL_SUPPLY_CAP: "it has no supply cap, reported as unlimited",
    GET_PRICE_ORACLE_MIDDLEWARE: (
        "its price oracle was read through the older getPriceOracle()"
    ),
}

_UNPRICEABLE_BLOCKS = "updateMarketsBalances and every execute on this market"

# ERC20 calls whose arguments name who receives (or may later pull) the tokens.
_TOKEN_MOVES = {
    "0x" + function_signature_to_4byte_selector(signature).hex(): signature.split("(")[
        0
    ]
    for signature in (
        "transfer(address,uint256)",
        "approve(address,uint256)",
        "transferFrom(address,address,uint256)",
    )
}

# Markets whose substrates grant (target, selector) calls made by an executor,
# with the Fuse Whitelist types whose source was read to check neither more; the
# first is the public one. RWAOperationFuse is its earlier build.
_TARGET_CALL_FUSES = {
    IporFusionMarkets.ASYNC_ACTION: ("AsyncActionFuse",),
    IporFusionMarkets.EXTERNAL_STATE: (
        "ExternalStateOperationFuse",
        "RWAOperationFuse",
    ),
}

# Fuses of those markets that never call a granted target.
_NO_TARGET_CALL_TYPES = frozenset(
    {
        "AsyncActionBalanceFuse",
        "ExternalStateBalanceFuse",
        "ExternalStateRescueFuse",
        "ExternalStateUnpauseFuse",
    }
)


class WithdrawQueue(Protocol):
    """The WithdrawManager state the reconciliation needs."""

    @property
    def shares_to_release(self) -> Shares: ...
    @property
    def shares_to_release_assets(self) -> Amount | None: ...


class UnpriceableToken(Protocol):
    """A token a balance fuse prices via the PriceOracleMiddleware, which
    cannot price it (see `ipor_fusion.readers.unpriceable`)."""

    @property
    def market_id(self) -> MarketId: ...
    @property
    def token(self) -> str: ...
    @property
    def via(self) -> str: ...
    @property
    def zero_balance_reverts(self) -> bool: ...
    @property
    def position_open(self) -> bool | None: ...
    @property
    def morpho_collateral(self) -> bool: ...
    @property
    def price_source(self) -> str | None: ...


class VaultState(Protocol):
    """The fetched vault state validation runs on.

    Amounts are raw on-chain integers in the underlying asset's decimals.
    ``None`` collections mean "not read" (a chain without the reader, or a
    vault that predates the getter).
    """

    @property
    def vault(self) -> PlasmaVaultAddress: ...
    @property
    def chain_id(self) -> ChainId: ...
    @property
    def block_number(self) -> int: ...
    @property
    def block_timestamp(self) -> Timestamp: ...
    @property
    def asset(self) -> ChecksumAddress: ...
    @property
    def asset_symbol(self) -> str: ...
    @property
    def asset_decimals(self) -> Decimals: ...
    @property
    def asset_price_usd(self) -> float | None: ...
    @property
    def total_assets(self) -> Amount: ...
    @property
    def underlying_balance_on_vault(self) -> Amount: ...
    @property
    def stored_markets_total(self) -> Amount | None:
        """The global market total the vault stores; None when not read."""
        ...

    @property
    def unrealized_management_fee(self) -> Amount | None:
        """``getUnrealizedManagementFee()``, None when not read."""
        ...

    @property
    def rewards_manager_balance(self) -> Amount | None:
        """The RewardsClaimManager's balanceOf(), part of totalAssets; 0
        without a manager, None when it could not be read."""
        ...

    @property
    def price_oracle(self) -> ChecksumAddress: ...
    @property
    def balance_fuses(self) -> Sequence[BalanceFuse]: ...
    @property
    def market_substrates(self) -> Mapping[MarketId, Sequence[bytes]] | None: ...
    @property
    def fuse_markets(self) -> Mapping[FuseAddress, MarketId] | None: ...
    @property
    def fuses(self) -> Sequence[FuseAddress]: ...
    @property
    def dependency_graph(self) -> Mapping[MarketId, Sequence[MarketId]] | None: ...
    @property
    def withdraw_manager_data(self) -> WithdrawQueue | None: ...
    @property
    def lending_health(self) -> VaultLendingHealth | None: ...
    @property
    def unpriceable_priced_tokens(self) -> Sequence[UnpriceableToken] | None: ...
    @property
    def unimplemented_getters(self) -> Sequence[str]: ...
    @property
    def failed_reads(self) -> Sequence[str]:
        """Validation inputs whose read failed (``lending_health``,
        ``unpriceable_priced_tokens``), so their checks did not run, and optional
        data the node did not answer (``stored_markets_total``, ...)."""
        ...

    @property
    def market_balances(self) -> Mapping[MarketId, Amount]: ...
    @property
    def erc20(self) -> Erc20Holdings: ...


@dataclass(frozen=True)
class Finding:
    """One check result. ``message`` is the human-readable line; the uncovered
    ERC20 finding spans several lines (a heading plus one line per token)."""

    check: Check
    severity: Severity
    message: str


@dataclass(frozen=True)
class Reconciliation:
    """``totalAssets`` against what the vault's markets, idle underlying and
    rewards claim manager add up to. Raw amounts are in the underlying asset's decimals; ``*_usd`` values
    are 0 when the asset has no USD price (``on_chain_total_assets_usd``:
    ``None``).

    Balance fuses already value non-underlying ERC20s (via
    ERC20_VAULT_BALANCE), so ``sum`` is balance fuses plus idle underlying
    plus the rewards claim manager's balance, minus the unrealized management
    fee where ``totalAssets`` nets it (``management_fee_netted``);
    ``erc20_direct_total`` is informational and never added to it.
    """

    balance_fuses_total: Amount
    balance_fuses_total_usd: float
    underlying_on_vault: Amount
    underlying_on_vault_usd: float
    # RewardsClaimManager.balanceOf(): vested rewards totalAssets counts
    # (0 without a manager or when it could not be read).
    rewards_manager_balance: Amount
    rewards_manager_balance_usd: float
    # The unrealized management fee totalAssets subtracts, on vaults whose
    # contracts net it (before ipor-fusion #475); 0 on a vault returning gross.
    management_fee_netted: Amount
    management_fee_netted_usd: float
    erc20_direct_total: Amount
    erc20_direct_total_usd: float
    sum: Amount
    sum_usd: float
    on_chain_total_assets: Amount
    on_chain_total_assets_usd: float | None
    delta: Amount
    delta_usd: float
    # abs(delta) as a percent of totalAssets; 0.0 also when totalAssets is 0
    # and delta is not, where it is undefined: see delta_percent_or_none.
    delta_percent: float
    # sharesToRelease of the WithdrawManager converted to assets.
    pending_withdrawals: Amount
    pending_withdrawals_usd: float
    # totalAssets minus idle underlying and the rewards claim manager's
    # balance: the global market total the vault
    # stores, which per-market caches drift from after partial refreshes.
    implied_market_total: Amount

    @property
    def delta_percent_or_none(self) -> float | None:
        """``delta_percent``, or ``None`` when ``totalAssets`` is 0 and the
        delta is not: no percentage exists there. Zero against zero is 0.0,
        agreement."""
        if self.on_chain_total_assets == 0 and self.delta != 0:
            return None
        return self.delta_percent

    @property
    def market_storage_divergence(self) -> Amount:
        return Amount(self.balance_fuses_total - self.implied_market_total)


@dataclass(frozen=True)
class VaultValidation:
    """Validation of one vault at ``block_number``.

    ``findings`` keep the order checks run in; ``criticals``, ``warnings`` and
    ``ok`` are their messages by severity, and ``verdict`` the worst severity
    found. Raw amounts are in the underlying ``asset``'s decimals.
    """

    vault: PlasmaVaultAddress
    chain_id: ChainId
    block_number: int
    block_timestamp: Timestamp
    asset: ChecksumAddress
    asset_symbol: str
    asset_decimals: Decimals
    asset_price_usd: float | None
    findings: tuple[Finding, ...]
    reconciliation: Reconciliation
    erc20: Erc20Holdings
    lending_health: VaultLendingHealth | None
    verdict: Verdict = field(init=False)
    criticals: tuple[str, ...] = field(init=False)
    warnings: tuple[str, ...] = field(init=False)
    ok: tuple[str, ...] = field(init=False)

    def __post_init__(self) -> None:
        by_severity = {
            severity: tuple(f.message for f in self.findings if f.severity == severity)
            for severity in ("critical", "warning", "ok")
        }
        verdict: Verdict = (
            "critical"
            if by_severity["critical"]
            else "warning"
            if by_severity["warning"]
            else "ok"
        )
        object.__setattr__(self, "verdict", verdict)
        object.__setattr__(self, "criticals", by_severity["critical"])
        object.__setattr__(self, "warnings", by_severity["warning"])
        object.__setattr__(self, "ok", by_severity["ok"])


def validate_vault(
    ctx: Web3Context,
    vault: PlasmaVaultAddress,
    *,
    block: int | None = None,
    metadata: bool = False,
    fuse_whitelist: bool = True,
) -> VaultValidation:
    """Fetch the vault's snapshot at one block (`fetch_vault_data`: ``block``,
    else the context's numeric default block, else the latest) and validate
    it; ``ctx`` itself is not modified.

    The checks need no display metadata, so by default the snapshot has no
    `token_symbols` / `token_decimals` and the ERC20 holdings are named
    ``"?"``; ``metadata=True`` adds one batched, cached read that names them
    in the holdings and findings. They use no event log either, so the
    snapshot is read with ``event_scans=False``.

    ``fuse_whitelist`` (default) also reads the chain's Fuse Whitelist at the
    same block, which needs the ``ipor-abi`` registry (one cached GitHub
    download); a registry or RPC failure becomes an ``incomplete_read``
    warning, never an exception."""
    data = fetch_vault_data(
        ctx, vault, block=block, metadata=metadata, event_scans=False
    )
    whitelist: FuseWhitelistCheck | None = None
    whitelist_error: str | None = None
    if fuse_whitelist:
        log = witness_log(data.chain_id, data.block_number, data.block_timestamp)
        pinned = ctx.at_block(data.block_number)
        witness_batches(pinned, log)
        try:
            whitelist = read_vault_fuse_whitelist(pinned, data)
        except FUSE_WHITELIST_READ_ERRORS as exc:
            whitelist_error = type(exc).__name__
        fetched = getattr(data, "block_witness", None)
        if log and isinstance(fetched, BlockWitness):
            data = replace(data, block_witness=fetched.merge(log.report()))
    validation = validate_vault_state(data, fuse_whitelist=whitelist)
    if whitelist_error is None:
        return validation
    unread = Finding(
        "incomplete_read",
        "warning",
        f"WARNING — Fuse Whitelist ({whitelist_error}) could not be read:"
        " the vault's fuses were not checked against it",
    )
    return replace(validation, findings=(*validation.findings, unread))


def _vault_fuses(state: VaultState) -> dict[FuseAddress, MarketId]:
    """Action fuses and balance fuses of the vault, each with its market. A fuse
    of market 0 holds no allocation, so the whitelist check skips it."""
    fuses = {f: m for f, m in (state.fuse_markets or {}).items() if m != 0}
    fuses.update({bf.fuse: bf.market_id for bf in state.balance_fuses})
    return fuses


def _fuses_without_market(state: VaultState) -> list[FuseAddress]:
    """Fuses whose ``MARKET_ID()`` could not be read: the whitelist and orphan
    fuse checks, which work per market, cannot cover them."""
    known = {*(state.fuse_markets or {}), *(bf.fuse for bf in state.balance_fuses)}
    return [fuse for fuse in state.fuses if fuse not in known]


def read_vault_fuse_whitelist(
    ctx: Web3Context, state: VaultState
) -> FuseWhitelistCheck | None:
    """The Fuse Whitelist state of the snapshot's fuses, read at ``ctx``'s
    block; ``None`` when the chain publishes no whitelist."""
    whitelist = fuse_whitelist_for_chain(state.chain_id)
    if whitelist is None:
        return None
    return check_fuses(ctx, whitelist, _vault_fuses(state))


def validate_vault_state(
    state: VaultState, *, fuse_whitelist: FuseWhitelistCheck | None = None
) -> VaultValidation:
    """Validate an already-fetched snapshot; reads nothing. ``fuse_whitelist``
    (from `read_vault_fuse_whitelist`) adds the ``fuse_whitelist`` check."""
    reconciliation = _reconcile(state)
    findings = [
        *_inconsistent_block_findings(state),
        *_unimplemented_getter_findings(state),
        *_rewards_manager_findings(state),
        *_orphan_fuse_findings(state),
        *_missing_erc20_dependency_findings(state),
        *_dependency_without_balance_fuse_findings(state),
        *_hyperlend_untracked_asset_findings(state),
        *_hyperlend_malformed_substrate_findings(state),
        *_noncanonical_substrate_findings(state),
        *_free_recipient_findings(state, fuse_whitelist),
        *_unpriceable_token_findings(state),
        *_lending_health_findings(state),
        *_euler_pool_debt_findings(state),
        *_failed_read_findings(state),
        *_unvalued_pending_withdrawals_findings(state),
        *_reconciliation_findings(state, reconciliation),
        *_erc20_findings(state, state.erc20),
        *_fuse_whitelist_findings(state, fuse_whitelist),
        *_hypercore_findings(state),
    ]
    return VaultValidation(
        vault=state.vault,
        chain_id=state.chain_id,
        block_number=state.block_number,
        block_timestamp=state.block_timestamp,
        asset=state.asset,
        asset_symbol=state.asset_symbol,
        asset_decimals=state.asset_decimals,
        asset_price_usd=state.asset_price_usd,
        findings=tuple(findings),
        reconciliation=reconciliation,
        erc20=state.erc20,
        lending_health=state.lending_health,
    )


@runtime_checkable
class _WitnessedSnapshot(Protocol):
    """A snapshot that says which blocks its batched reads ran in (`VaultData`
    does); `VaultState` itself does not require it."""

    @property
    def block_witness(self) -> BlockWitness | None: ...


def _inconsistent_block_findings(state: VaultState) -> list[Finding]:
    if not isinstance(state, _WitnessedSnapshot):
        return []
    witness = state.block_witness
    if witness is None or witness.status != "differs":
        return []
    return [
        Finding("inconsistent_block", "warning", inconsistent_block_message(witness))
    ]


def _reconcile(state: VaultState) -> Reconciliation:
    market_balances = state.market_balances
    erc20 = state.erc20
    decimals = state.asset_decimals
    price = state.asset_price_usd

    balance_fuses_total = Amount(0)
    balance_fuses_usd = 0.0
    for balance in market_balances.values():
        balance_fuses_total = Amount(balance_fuses_total + balance)
        if price is not None:
            balance_fuses_usd += (balance / 10**decimals) * price

    underlying = state.underlying_balance_on_vault
    underlying_usd = 0.0
    if underlying > 0 and price is not None:
        underlying_usd = (underlying / 10**decimals) * price

    rewards = state.rewards_manager_balance or Amount(0)
    rewards_usd = _usd(rewards, decimals, price)

    on_chain = state.total_assets
    gross = Amount(balance_fuses_total + underlying + rewards)
    fee = _netted_management_fee(state, underlying + rewards)
    fee_usd = _usd(fee, decimals, price)
    total = Amount(gross - fee)
    total_usd = balance_fuses_usd + underlying_usd + rewards_usd - fee_usd
    delta = Amount(total - on_chain)
    delta_usd = (
        abs(total_usd - (on_chain / 10**decimals * price)) if price is not None else 0.0
    )
    delta_percent = abs(delta / on_chain * 100) if on_chain else 0.0

    # totalAssets reads the global market total while balance fuses report
    # per-market caches; they diverge after withdrawals with sharesToRelease,
    # which refresh only the markets the instant-withdrawal fuses touch.
    pending = Amount(0)
    pending_usd = 0.0
    queue = state.withdraw_manager_data
    if queue and queue.shares_to_release > 0:
        assets = queue.shares_to_release_assets
        if assets is not None:
            pending = assets
            if price is not None:
                pending_usd = (assets / 10**decimals) * price

    return Reconciliation(
        balance_fuses_total=balance_fuses_total,
        balance_fuses_total_usd=balance_fuses_usd,
        underlying_on_vault=underlying,
        underlying_on_vault_usd=underlying_usd,
        rewards_manager_balance=rewards,
        rewards_manager_balance_usd=rewards_usd,
        management_fee_netted=fee,
        management_fee_netted_usd=fee_usd,
        erc20_direct_total=erc20.value_in_asset,
        erc20_direct_total_usd=erc20.value_usd,
        sum=total,
        sum_usd=total_usd,
        on_chain_total_assets=on_chain,
        on_chain_total_assets_usd=(on_chain / 10**decimals * price)
        if price is not None
        else None,
        delta=delta,
        delta_usd=delta_usd,
        delta_percent=delta_percent,
        pending_withdrawals=pending,
        pending_withdrawals_usd=pending_usd,
        implied_market_total=Amount(max(0, on_chain + fee - underlying - rewards)),
    )


def _usd(amount: int, decimals: int, price: float | None) -> float:
    return (amount / 10**decimals) * price if amount and price is not None else 0.0


def _netted_management_fee(state: VaultState, outside_markets: int) -> Amount:
    """The unrealized management fee ``totalAssets`` subtracts, 0 when it
    returns gross.

    PlasmaVault contracts before ipor-fusion #475 (Feb 2026) return
    ``max(0, gross - fee)``, later ones ``gross``, where gross is idle
    underlying plus the stored global market total plus the rewards manager's
    balance. The deployed version is not readable, so the formula is decided by
    which one ``totalAssets`` matches, from the stored global total rather than
    the per-market caches the reconciliation compares (a drift between those
    must not pass for the fee). Without the stored total, the fee or a match,
    nothing is netted.
    """
    fee, stored = state.unrealized_management_fee, state.stored_markets_total
    if not fee or stored is None:
        return Amount(0)
    gross = outside_markets + stored
    if state.total_assets == gross or state.total_assets != max(0, gross - fee):
        return Amount(0)
    return Amount(min(fee, gross))


def _unimplemented_getter_findings(state: VaultState) -> list[Finding]:
    return [
        Finding(
            "unimplemented_getter",
            "warning",
            f"WARNING — vault predates {getter}: {_UNIMPLEMENTED_GETTER_IMPACT[getter]}",
        )
        for getter in state.unimplemented_getters
    ]


def _rewards_manager_findings(state: VaultState) -> list[Finding]:
    if state.rewards_manager_balance is not None:
        return []
    return [
        Finding(
            "rewards_manager_balance",
            "warning",
            "WARNING — the rewards claim manager or its balanceOf() could not be "
            "read: totalAssets includes that balance, so the reconciliation "
            "leaves it out and its delta may be that balance",
        )
    ]


@runtime_checkable
class _HyperCoreSnapshot(Protocol):
    """A snapshot that carries the HyperCore market state (`VaultData` does);
    `VaultState` itself does not require it."""

    @property
    def hypercore(self) -> HyperCoreVaultState | None: ...


def _hypercore_findings(state: VaultState) -> list[Finding]:
    if not isinstance(state, _HyperCoreSnapshot) or state.hypercore is None:
        return []
    return [
        *_hypercore_nav_findings(state.hypercore),
        *_hypercore_perp_findings(state.hypercore.nav),
        *_hypercore_perp_asset_findings(state.hypercore),
    ]


def _hypercore_nav_findings(hypercore: HyperCoreVaultState) -> list[Finding]:
    """The balance fuse against the SDK's valuation. ``balanceOf()`` returns
    the value cached at enqueue while an action is pending and the live NAV
    otherwise, so the expected figure depends on the pending state; with any
    of the three unread there is nothing to compare (an incomplete read)."""
    fuse_value, pending = hypercore.balance_fuse_value_wad, hypercore.pending
    expected = hypercore.expected_balance_fuse_value_wad
    if fuse_value is None or pending is None or expected is None:
        return []
    source = "the value cached at enqueue" if pending.pending else "the live NAV"
    line = (
        f"HyperCore balance fuse {format_fixed(fuse_value, WAD_DECIMALS)} USD "
        f"vs {source} {format_fixed(expected, WAD_DECIMALS)} USD"
    )
    if fuse_value == expected:
        return [Finding("hypercore_nav", "ok", line)]
    return [
        Finding(
            "hypercore_nav",
            "warning",
            f"WARNING — {line} (fuse - expected = {fuse_value - expected} wad): "
            "the SDK's valuation and the contract disagree; "
            "investigate before relying on totalAssets",
        )
    ]


def _hypercore_perp_findings(nav: HyperCoreNav) -> list[Finding]:
    """``HyperCoreValuationLib`` counts the summed perp equity as 0 without a
    ``SpotToken(0)`` grant to price it. The NAV keeps a spot leg for every
    grant, also at zero balance, so a missing leg is a missing grant."""
    equity = sum(
        leg.account_value for leg in (nav.native_perp, *nav.hip3) if leg is not None
    )
    if equity == 0 or any(leg.token_index == USDC_TOKEN_INDEX for leg in nav.spot):
        return []
    return [
        Finding(
            "hypercore_perp_uncounted",
            "warning",
            f"WARNING — HyperCore perp equity {format_fixed(equity, USD6_DECIMALS)} "
            "USDC is left out of the HyperCore NAV and totalAssets: the vault "
            "has no SpotToken(0) grant to price it",
        )
    ]


def _hypercore_perp_asset_findings(hypercore: HyperCoreVaultState) -> list[Finding]:
    return [
        Finding(
            "hypercore_perp_unsupported",
            "warning",
            f"WARNING — PerpMarket grant of asset {asset}: neither a native nor a "
            "HIP-3 perp asset, so the grant authorizes no order",
        )
        for asset in hypercore.unsupported_perp_assets
    ]


def _fuse_whitelist_findings(
    state: VaultState, check: FuseWhitelistCheck | None
) -> list[Finding]:
    unread = _unread_fuse_market_findings(state)
    if check is None:
        return unread
    fuses = _vault_fuses(state)
    issues = fuse_whitelist_issues(
        check, fuses, (bf.fuse for bf in state.balance_fuses)
    )
    unread = [*_uncovered_fuse_findings(check, fuses), *unread]
    if not issues and not unread:
        return [
            Finding(
                "fuse_whitelist", "ok", "Every fuse is active in the Fuse Whitelist"
            )
        ]
    findings = [
        Finding("fuse_whitelist", "warning", f"WARNING — {issue.message}")
        for issue in issues
    ]
    return [*findings, *unread]


def _uncovered_fuse_findings(
    check: FuseWhitelistCheck, fuses: Iterable[FuseAddress]
) -> list[Finding]:
    """Fuses of the vault that ``check`` was not made for, as when it was read
    for an older snapshot."""
    uncovered = [fuse for fuse in fuses if fuse not in check.entries]
    if not uncovered:
        return []
    return [
        Finding(
            "incomplete_read",
            "warning",
            f"WARNING — the Fuse Whitelist check has no entry for {', '.join(uncovered)}:"
            " not checked against the Fuse Whitelist",
        )
    ]


def _unread_fuse_market_findings(state: VaultState) -> list[Finding]:
    unchecked = _fuses_without_market(state)
    if not unchecked:
        return []
    return [
        Finding(
            "incomplete_read",
            "warning",
            f"WARNING — MARKET_ID() of {', '.join(unchecked)} could not be read:"
            " not checked for a missing balance fuse or against the Fuse Whitelist",
        )
    ]


def _orphan_fuse_findings(state: VaultState) -> list[Finding]:
    """Action fuses whose market has no balance fuse: their positions silently
    bypass ``totalAssets``. Flow-through markets (flash loans, swaps) are
    excluded by ``find_orphan_fuse_markets``."""
    if not state.fuse_markets:
        return []
    balance_markets = {bf.market_id for bf in state.balance_fuses}
    orphans = find_orphan_fuse_markets(state.fuse_markets, balance_markets)
    return [
        Finding(
            "orphan_fuse",
            "critical",
            f"CRITICAL — action fuse(s) registered for market "
            f"{format_market_label(market_id)} but no balance fuse — positions "
            f"via these fuses will not contribute to totalAssets: "
            f"{', '.join(fuses)}",
        )
        for market_id, fuses in orphans.items()
    ]


def _erc20_market_addresses(state: VaultState) -> set[str]:
    """Lowercase token addresses tracked by ERC20_VAULT_BALANCE; a substrate
    holds the address in its low 20 bytes."""
    raws = (state.market_substrates or {}).get(
        IporFusionMarkets.ERC20_VAULT_BALANCE, []
    )
    return {f"0x{raw.hex()[24:]}".lower() for raw in raws if len(raw.hex()) == 64}


def _missing_erc20_dependency_findings(state: VaultState) -> list[Finding]:
    """Balance-fuse markets whose dependency graph omits ERC20_VAULT_BALANCE.

    Only relevant when the vault holds non-underlying tokens idle: those are
    tracked by ERC20_VAULT_BALANCE, and markets touching them must depend on it
    so ``updateMarketsBalances(market)`` refreshes that cache. Idle underlying
    is already in ``totalAssets`` via ERC4626 base accounting, so a
    single-asset vault needs no such edge.
    """
    if not erc20_balance_tracks_non_underlying(
        _erc20_market_addresses(state), state.asset
    ):
        return []
    balance_markets = {bf.market_id for bf in state.balance_fuses}
    if not balance_markets:
        return []
    missing = find_markets_missing_erc20_dependency(
        balance_markets, state.dependency_graph or {}
    )
    return [
        Finding(
            "missing_erc20_dependency",
            "critical",
            f"CRITICAL — market {format_market_label(market_id)} has a balance "
            f"fuse but its dependency graph omits ERC20_VAULT_BALANCE — "
            f"updateMarketsBalances({market_id}) will not refresh the ERC20 "
            f"cache, causing totalAssets drift after deposits/withdrawals "
            f"through this market",
        )
        for market_id in missing
    ]


def _dependency_without_balance_fuse_findings(state: VaultState) -> list[Finding]:
    """Dependency edges to a market without a balance fuse.

    A refresh expands the graph transitively and reverts with
    ``MarketWithoutBalanceFuse`` on the first market that has none, so every
    ``execute`` touching a market that reaches it reverts. Market 62 has no
    balance fuse and allows no edge, so only the removal is advised for it.
    """
    balance_markets = {bf.market_id for bf in state.balance_fuses}
    sources: dict[MarketId, list[MarketId]] = {}
    for market_id, deps in (state.dependency_graph or {}).items():
        for dep in deps:
            if dep and dep not in balance_markets:
                sources.setdefault(dep, []).append(market_id)
    return [
        Finding(
            "dependency_without_balance_fuse",
            "critical",
            f"CRITICAL — market {format_market_label(dep)} has no balance fuse "
            f"but is a dependency of "
            f"{', '.join(format_market_label(m) for m in sorted(sources[dep]))} "
            f"— every balance refresh that reaches it reverts with "
            f"MarketWithoutBalanceFuse({dep}) — fix: {_balance_edge_fix(dep)}",
        )
        for dep in sorted(sources)
    ]


def _balance_edge_fix(market_id: MarketId) -> str:
    if market_id == IporFusionMarkets.RESERVE_VAULT_BOOST:
        return (
            f"remove the edge (market {market_id} only lists the reserve vaults "
            "to settle: it takes no balance fuse and no dependency edge)"
        )
    return f"register a balance fuse for market {market_id} or remove the edge"


def _hyperlend_untracked_asset_findings(state: VaultState) -> list[Finding]:
    """Granted Hyperlend assets that ERC20_VAULT_BALANCE does not track.

    A withdrawal or a borrow moves the asset from market 63 onto the vault,
    where only an ERC20_VAULT_BALANCE substrate values it (the underlying is
    counted by the ERC4626 base accounting). Without that grant the amount is
    in no market, so ``totalAssets`` understates the vault. The position is
    not read, so this is latent exposure: a warning.
    """
    hyperlend = IporFusionMarkets.HYPERLEND
    erc20 = IporFusionMarkets.ERC20_VAULT_BALANCE
    tracked = _erc20_market_addresses(state) | {state.asset.lower()}
    untracked = sorted(
        {
            info.address
            for raw in (state.market_substrates or {}).get(hyperlend, [])
            if (info := decode_substrate(raw, market_id=hyperlend)).address
            and info.address.lower() not in tracked
        }
    )
    # The order matters on chain: an edge to a market without a balance fuse
    # reverts every refresh of market 63 (MarketWithoutBalanceFuse).
    fix = f"grant it as a substrate of {format_market_label(erc20)}"
    if erc20 not in {bf.market_id for bf in state.balance_fuses}:
        fix = f"register an Erc20BalanceFuse for market {erc20}, then {fix}"
    if find_markets_missing_erc20_dependency({hyperlend}, state.dependency_graph or {}):
        fix += f", then add the dependency edge {hyperlend} -> {erc20}"
    return [
        Finding(
            "untracked_erc20_asset",
            "warning",
            f"WARNING — market {format_market_label(hyperlend)}: granted asset "
            f"{address} is not an ERC20_VAULT_BALANCE substrate — an amount of "
            f"it withdrawn from or borrowed on Hyperlend and left on the vault "
            f"is in no market, so totalAssets omits it — fix: {fix}",
        )
        for address in untracked
    ]


def _hyperlend_malformed_substrate_findings(state: VaultState) -> list[Finding]:
    """Hyperlend substrate words the contracts do not read as granted.

    A MaxLtv word with non-zero reserved bits reverts the cap check once the
    vault has debt; any other malformed word is skipped by the fuses and the
    valuation. The position is not read, so both are warnings.
    """
    hyperlend = IporFusionMarkets.HYPERLEND
    label = format_market_label(hyperlend)
    findings: list[Finding] = []
    for raw in (state.market_substrates or {}).get(hyperlend, []):
        info = decode_substrate(raw, market_id=hyperlend)
        if not info.is_error:
            continue
        if info.type_label == "MAX_LTV":
            effect = (
                "is a MaxLtv word with non-zero reserved bits (247..64) — every "
                "borrow and, while the vault has debt, every collateral disable "
                "and withdrawal of collateral reverts with "
                "HyperlendInvalidMaxLtvSubstrate — fix: grant the substrate "
                "list again with a canonical MaxLtv word"
            )
        else:
            effect = (
                "is neither an Asset nor a MaxLtv word — the fuses and the "
                "valuation skip it, so it grants nothing — fix: grant the "
                "substrate list again without it"
            )
        findings.append(
            Finding(
                "malformed_substrate",
                "warning",
                f"WARNING — market {label}: substrate 0x{raw.hex()} {effect}",
            )
        )
    return findings


def _noncanonical_substrate_findings(state: VaultState) -> list[Finding]:
    """Words ``decode_substrate`` reports as noncanonical, in any market read
    but Hyperlend, which has its own findings. Other decoding errors (an unknown
    type) are a gap of the SDK, not of the vault, and are not reported.
    """
    return [
        Finding(
            "malformed_substrate",
            "warning",
            f"WARNING — market {format_market_label(market_id)}: substrate "
            f"0x{raw.hex()} is not a canonical word — no action reads it as a "
            f"grant — fix: grant the substrate list again with the canonical "
            f"word or without it",
        )
        for market_id, words in sorted((state.market_substrates or {}).items())
        if market_id != IporFusionMarkets.HYPERLEND
        for raw in words
        if decode_substrate(raw, market_id=market_id).type_label == "noncanonical"
    ]


def _token_move_grants(state: VaultState, market_id: MarketId) -> list[str]:
    """``<call> on <token>`` for each token-moving call the market grants."""
    grants = set()
    for raw in (state.market_substrates or {}).get(market_id, []):
        info = decode_substrate(raw, market_id=market_id)
        move = _TOKEN_MOVES.get(info.extra.get("selector", ""))
        if move is None or info.address is None or int(info.address, 16) == 0:
            continue
        grants.add(f"{move} on {info.address}")
    return sorted(grants)


def _unread_fuses_note(
    fuses: list[FuseAddress], check: FuseWhitelistCheck | None, market_id: MarketId
) -> str:
    """Which of ``fuses`` the recipient claim was not verified for."""
    entries = check.entries if check else {}
    read = _TARGET_CALL_FUSES[market_id]
    unread = [f for f in fuses if f not in entries or entries[f].type_name not in read]
    if not unread:
        return ""
    return (
        f"; not verified for {', '.join(unread)}, which the Fuse Whitelist does "
        f"not confirm to be a {read[0]}"
    )


def _fuses_calling_targets(
    state: VaultState, check: FuseWhitelistCheck | None, market_id: MarketId
) -> list[FuseAddress]:
    """Installed action fuses of the market that may make the granted calls:
    all but those the Fuse Whitelist types as never making them."""
    entries = check.entries if check else {}
    return sorted(
        fuse
        for fuse, market in (state.fuse_markets or {}).items()
        if market == market_id
        and not (fuse in entries and entries[fuse].type_name in _NO_TARGET_CALL_TYPES)
    )


def _free_recipient_findings(
    state: VaultState, check: FuseWhitelistCheck | None
) -> list[Finding]:
    """Grants that let the caller of a fuse pick who gets the tokens."""
    findings = []
    for market_id, (fuse_name, *_) in _TARGET_CALL_FUSES.items():
        grants = _token_move_grants(state, market_id)
        fuses = _fuses_calling_targets(state, check, market_id)
        if not grants or not fuses:
            continue
        findings.append(
            Finding(
                "free_recipient",
                "warning",
                f"WARNING — market {format_market_label(market_id)}: substrates "
                f"grant {', '.join(grants)} to the market's executor, and action "
                f"fuse(s) {', '.join(fuses)} are installed — the public "
                f"{fuse_name} checks the target and the selector of a call, not "
                f"its arguments, so the holder of ALPHA_ROLE may choose the "
                f"recipient of the executor's tokens"
                f"{_unread_fuses_note(fuses, check, market_id)}",
            )
        )
    return findings


def _unpriceable_token_findings(state: VaultState) -> list[Finding]:
    """Critical only when ``balanceOf()`` demonstrably reverts now; a latent or
    unread position is a warning."""
    return [
        _unpriceable_token_finding(t) for t in state.unpriceable_priced_tokens or []
    ]


def _unpriceable_token_finding(token: UnpriceableToken) -> Finding:
    source = (
        f"its price source {token.price_source} reverts"
        if token.price_source
        else "it has no price source"
    )
    head = (
        f"market {format_market_label(token.market_id)}: {token.via} — "
        f"PriceOracleMiddleware.getAssetPrice({token.token}) reverts ({source})"
    )
    if token.zero_balance_reverts:
        return Finding(
            "unpriceable_token",
            "critical",
            f"CRITICAL — {head} — balanceOf() reverts even with no position, "
            f"which blocks {_UNPRICEABLE_BLOCKS}",
        )
    if token.position_open:
        return Finding(
            "unpriceable_token",
            "critical",
            f"CRITICAL — {head} — the vault holds it, so balanceOf() reverts "
            f"now and blocks {_UNPRICEABLE_BLOCKS}",
        )
    if token.position_open is None:
        position = (
            "position not read, so current impact is unknown; balanceOf() "
            "reverts while the vault holds any"
        )
    else:
        position = (
            "the vault holds none in this position, so it does not revert yet, "
            "but anyone can open one for the vault (deposits on its behalf "
            "need no consent); balanceOf() then reverts"
        )
    fix = "add a price source"
    if token.morpho_collateral:
        fix += (
            ", or, if every Morpho market of this market is and stays "
            "supply-only (no borrow, no collateral counted in NAV), register "
            "a deployed MorphoOnlyLiquidityBalanceFuse as its balance fuse; "
            "it values supply only"
        )
    return Finding(
        "unpriceable_token",
        "warning",
        f"WARNING — {head} — {position} and blocks {_UNPRICEABLE_BLOCKS} — fix: {fix}",
    )


_FAILED_READ_IMPACT = {
    "lending_health": "the liquidation risk of the lending positions is unknown",
    "unpriceable_priced_tokens": "tokens the price oracle cannot price were not "
    "looked for",
    "stored_markets_total": "whether totalAssets leaves out the unrealized "
    "management fee is unknown, so the reconciliation does not net it",
    "fee_manager": "the FeeManager's fees and recipients are missing",
    "withdraw_manager": "whether the vault has a WithdrawManager is unknown: its "
    "window, fees and pending requests are missing, and any pending withdrawals "
    "count as 0 in the reconciliation",
    "withdraw_window": "the WithdrawManager's window is shown as 0",
    "shares_to_release": "pending withdrawals count as 0 in the reconciliation",
    "last_release_funds_timestamp": "the WithdrawManager's last release is shown "
    "as none",
    "aave_positions": "its positions are missing from the breakdown",
    "token_prices": "the position breakdown shows no USD values",
    "hypercore": "the HyperCore NAV was not valued or compared with its balance fuse",
    "hypercore_balance_fuse": "the HyperCore NAV was not compared with what its "
    "balance fuse reports",
    "hypercore_pending": "whether a HyperCore action is pending, and so whether "
    "the balance fuse reports a cached value, is unknown",
}


def _failed_read_findings(state: VaultState) -> list[Finding]:
    findings = []
    for read in state.failed_reads:
        name, _, detail = read.partition(": ")
        what = f"{name} ({detail})" if detail else name
        impact = _FAILED_READ_IMPACT.get(name, "its check did not run")
        findings.append(
            Finding(
                "incomplete_read",
                "warning",
                f"WARNING — {what} could not be read: {impact}",
            )
        )
    return findings


def _euler_pool_debt_findings(state: VaultState) -> list[Finding]:
    """EulerV2BalanceFuse counts the debt of the eVaults the market names as
    rows on a sub-account only: a pool borrowing on a vault without that row
    leaves its debt out of the market balance."""
    health = state.lending_health
    return [
        Finding(
            "euler_pool_debt_not_accounted",
            "warning",
            f"WARNING — {d.market_name}: EulerSwap pool {d.pool} owes {d.debt} "
            f"(raw) on Euler vault {d.borrow_vault} for sub-account "
            f"{d.sub_account}, which no eVault substrate of the market names; "
            "the balance fuse does not count this debt, so the market balance "
            "and NAV may be overstated — fix: grant the vault as an eVault "
            "substrate on that sub-account, together with the pool entry",
        )
        for d in (health.unaccounted_debts if health else [])
    ]


def _lending_health_findings(state: VaultState) -> list[Finding]:
    health = state.lending_health
    if not health or not health.has_lending_positions:
        return []
    findings = [
        Finding(
            "lending_health",
            "warning",
            f"WARNING — {u.protocol} {u.market_name}"
            f"{f' ({u.substrate_id})' if u.substrate_id else ''}: health unknown, "
            f"{u.reason}",
        )
        for u in health.unreadable
    ]
    for market in health.markets:
        # A row with neither value gives no risk metric to judge. Debt against a zero
        # limit has no usage but a critical health factor.
        if market.ltv_usage_percent is None and market.health_factor is None:
            continue
        ltv = f"{market.current_ltv:.4f}" if market.current_ltv is not None else "?"
        usage = (
            f"{market.ltv_usage_percent:.1f}%"
            if market.ltv_usage_percent is not None
            else "?"
        )
        health_factor = (
            f", health_factor={market.health_factor:.4f}"
            if market.health_factor is not None
            else ""
        )
        line = (
            f"{market.protocol} {market.market_name}: "
            f"LTV {ltv}/{market.max_ltv:.4f} "
            f"({usage} usage){health_factor}"
        )
        if market.is_critical:
            findings.append(
                Finding(
                    "lending_health",
                    "critical",
                    f"CRITICAL — {line} — NEAR LIQUIDATION",
                )
            )
        elif market.is_warning:
            findings.append(
                Finding(
                    "lending_health",
                    "warning",
                    f"WARNING — {line} — approaching liquidation",
                )
            )
        else:
            findings.append(Finding("lending_health", "ok", line))
    return findings


def _reconciliation_findings(
    state: VaultState, reconciliation: Reconciliation
) -> list[Finding]:
    total_assets = state.total_assets
    expected = reconciliation.sum
    # Zero totalAssets has no percentage, but a nonzero sum (either sign: fee
    # netting on drifted caches can go negative) still contradicts it.
    if total_assets <= 0 and expected == 0:
        return []
    decimals = state.asset_decimals
    symbol = state.asset_symbol
    percent = (
        abs(expected - total_assets) / total_assets * 100 if total_assets > 0 else None
    )
    terms = "Balance fuses + underlying"
    if reconciliation.rewards_manager_balance > 0:
        terms += " + rewards manager"
    if reconciliation.management_fee_netted > 0:
        terms += " - unrealized management fee"
    line = (
        f"{terms} = {_format_amount(expected, decimals)} "
        f"{symbol} vs totalAssets {_format_amount(total_assets, decimals)} "
        f"{symbol} ({'n/a' if percent is None else f'{percent:.2f}%'})"
    )
    if percent is not None and percent < 1.0:
        return [Finding("total_assets_reconciliation", "ok", line)]
    findings = [Finding("total_assets_reconciliation", "warning", line)]
    if reconciliation.pending_withdrawals > 0 and reconciliation.delta > 0:
        pending = _format_amount(reconciliation.pending_withdrawals, decimals)
        findings.append(
            Finding(
                "pending_withdrawals",
                "warning",
                f"Pending withdrawals: {pending} {symbol} "
                f"(sharesToRelease) — market storage may be stale",
            )
        )
    divergence = reconciliation.market_storage_divergence
    # With the rewards manager's balance unknown the divergence may be that
    # balance; the rewards_manager_balance warning says so instead.
    if abs(divergence) > 10**decimals and state.rewards_manager_balance is not None:
        findings.append(
            Finding(
                "market_storage_drift",
                "warning",
                f"Market storage drift: "
                f"{_format_amount(abs(divergence), decimals)} {symbol} between "
                f"sum(per-market) and global total — "
                f"updateMarketsBalances() needed for all markets",
            )
        )
    return findings


def _unvalued_pending_withdrawals_findings(state: VaultState) -> list[Finding]:
    queue = state.withdraw_manager_data
    if (
        queue is None
        or queue.shares_to_release <= 0
        or queue.shares_to_release_assets is not None
    ):
        return []
    return [
        Finding(
            "incomplete_read",
            "warning",
            "WARNING — the value of sharesToRelease could not be read: pending "
            "withdrawals count as 0 in the reconciliation",
        )
    ]


def _substrate_addresses(state: VaultState) -> set[str]:
    """Lowercase addresses among the substrates of every balance-fuse market."""
    substrates = state.market_substrates or {}
    return {
        sub_info.address.lower()
        for bf in state.balance_fuses
        for sub in substrates.get(bf.market_id, [])
        if (sub_info := decode_substrate(sub, market_id=bf.market_id)).address
    }


def _erc20_findings(state: VaultState, erc20: Erc20Holdings) -> list[Finding]:
    findings: list[Finding] = []
    if uncovered := _uncovered_erc20_lines(state, erc20):
        findings.append(
            Finding(
                "uncovered_erc20",
                "warning",
                "\n".join(["ERC20 holdings not covered by balance fuses:", *uncovered]),
            )
        )
    cached = erc20.market_cached_value
    stale_zero = cached > 0 and _erc20_zero_value_known(state, erc20)
    if stale_zero or diverging_non_underlying(erc20, state.asset) is not None:
        findings.append(
            Finding(
                "erc20_cache_stale",
                "warning",
                "updateMarketsBalances needed — ERC20_VAULT_BALANCE cache stale",
            )
        )
    findings.extend(
        Finding("missing_price_feed", "warning", f"No price feed for {token}")
        for token in erc20.unpriced_tokens
    )
    # Once per token: a market can grant one twice.
    unread = dict.fromkeys(
        f"{token.address} ({token.symbol})"
        for token in erc20.tokens
        if token.balance is None or token.decimals is None
    )
    findings.extend(
        Finding(
            "incomplete_read",
            "warning",
            f"WARNING — the balance or decimals of token {token} could not be read: "
            "it is left out of the ERC20 holdings and their checks",
        )
        for token in unread
    )
    return findings


def _erc20_zero_value_known(state: VaultState, erc20: Erc20Holdings) -> bool:
    asset = state.asset.lower()
    if state.market_substrates is None or any(
        not entry.lower().startswith(asset) for entry in erc20.unpriced_tokens
    ):
        return False
    tokens = {token.address.lower(): token for token in erc20.tokens}
    for substrate in state.market_substrates.get(
        IporFusionMarkets.ERC20_VAULT_BALANCE, []
    ):
        address = decode_substrate(
            substrate, market_id=IporFusionMarkets.ERC20_VAULT_BALANCE
        ).address
        if address is None:
            return False
        if address.lower() == state.asset.lower():
            continue
        token = tokens.get(address.lower())
        if token is None or token.balance != 0:
            return False
    return True


def _uncovered_erc20_lines(state: VaultState, erc20: Erc20Holdings) -> list[str]:
    """Held non-underlying tokens no balance fuse values, or values only from a
    stale ERC20_VAULT_BALANCE cache."""
    price = state.asset_price_usd
    cached = erc20.market_cached_value
    cached_usd = (
        cached / 10**state.asset_decimals * price if price and cached > 0 else 0
    )
    covered = _substrate_addresses(state)
    # Last read wins for a token granted twice.
    held = {token.address.lower(): token for token in erc20.tokens if token.balance}
    lines: list[str] = []
    for address in sorted(held):
        token = held[address]
        if (
            address == state.asset.lower()
            or token.decimals is None
            or token.balance is None
        ):
            continue
        usd = f" (${token.usd_value:,.2f})" if token.usd_value else ""
        row = (
            f"    {token.symbol:<16} "
            f"{_format_amount(token.balance, token.decimals)}{usd}"
        )
        if address not in covered:
            lines.append(f"{row} — not in any balance fuse substrate")
        elif cached_usd > 0 and cache_lags_value(token.usd_value or 0, cached_usd):
            lines.append(
                f"{row} — {usd.strip()} not reflected in totalAssets (stale cache)"
            )
    return lines


def _format_amount(raw: int, decimals: int) -> str:
    """A raw amount with thousands separators and at most six decimals."""
    if decimals == 0:
        return f"{raw:,}"
    integer_part, fractional_part = divmod(abs(raw), 10**decimals)
    frac_str = str(fractional_part).zfill(decimals)[:6].rstrip("0") or "0"
    sign = "-" if raw < 0 else ""
    return f"{sign}{integer_part:,}.{frac_str}"
