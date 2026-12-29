"""Check a `PlasmaVault.execute` batch before sending it: the caller's role,
each fuse's registration and market, and an `eth_simulateV1` run of the batch.

The static checks mirror what `PlasmaVault.execute` requires on chain: the
caller may call ``execute`` now, or has a ready scheduled operation for exactly
this calldata; every fuse is registered (``UnsupportedFuse``) and answers
``MARKET_ID()``; and every touched market but 0, with the markets its balance
dependency graph reaches, has a balance fuse (the vault delegatecalls each after
the actions; without one it reverts ``AddressEmptyCode``).

The static reads are at the base block; the simulation runs the batch from the
caller in the next block, 12 seconds later, and reads ``totalAssets`` before and
after. A pass is evidence for that state, not a guarantee for the block the
transaction lands in, and it covers what the static checks do not (substrates,
pre-hooks, market limits, protocol rules).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypedDict, TypeGuard

import requests
from eth_abi.exceptions import DecodingError
from eth_typing import ChecksumAddress
from eth_utils import function_signature_to_4byte_selector

from ipor_fusion.core.access import AccessManager, CallPermission
from ipor_fusion.core.block_witness import (
    WitnessLog,
    inconsistent_block_message,
    witness_log,
)
from ipor_fusion.core.context import Web3Context, witness_batches
from ipor_fusion.core.contract import Call
from ipor_fusion.core.fuse_action import FuseAction
from ipor_fusion.core.fuse_decoding import decode_execute_calldata, fuse_classes_for
from ipor_fusion.core.multicall import Multicall3, Multicall3Batch
from ipor_fusion.core.plasma_vault import PlasmaVault
from ipor_fusion.core.simulation import (
    SimulationObservation,
    VaultSimulator,
    simulate_v1_probe_error,
)
from ipor_fusion.core.simulation_result import SimulatedCallResult, SimulationResult
from ipor_fusion.errors import (
    ContractRevertError,
    EmptyCallResultError,
    ExecutePreflightError,
    RpcError,
    RpcMethodUnavailableError,
    RpcResponseError,
    SimulationError,
)
from ipor_fusion.fuse_whitelist import (
    FUSE_WHITELIST_READ_ERRORS,
    check_fuses,
    fuse_whitelist_for_chain,
    fuse_whitelist_issues,
)
from ipor_fusion.readers.hypercore import (
    HYPEREVM_CHAIN_ID,
    PRECOMPILE_GAS,
    HyperCoreReader,
)
from ipor_fusion.types import (
    AccessManagerAddress,
    Amount,
    ChainId,
    FuseAddress,
    MarketId,
    PlasmaVaultAddress,
    Severity,
    Verdict,
)
from ipor_fusion.types import PreflightCheck as PreflightCheck

# Market 0 is no market: the vault skips it when it updates balances.
_NO_MARKET = MarketId(0)

_EXECUTE_SELECTOR = function_signature_to_4byte_selector("execute((address,bytes)[])")
_MARKET_ID_SELECTOR = function_signature_to_4byte_selector("MARKET_ID()")
_PRECOMPILE_FAILED_SELECTOR = function_signature_to_4byte_selector(
    "HyperCorePrecompileFailed(address)"
)
# An eth_call's gas includes the transaction's intrinsic 21000; the probe sends
# no calldata, so the precompile gets exactly what is left.
_PROBE_GAS = 21_000 + PRECOMPILE_GAS
# What else a probe can fail with: any answer of the node, and transport errors below it.
_PROBE_ERRORS = (RpcError, requests.RequestException, OSError)
_PRECOMPILES_UNANSWERED = "the HyperCore precompiles do not answer an eth_call either"
_RANK: dict[Severity, int] = {"ok": 0, "warning": 1, "critical": 2}
_BPS = 10_000
# ERC4626 conversions and Aave's aToken mint round against the depositor, by
# about one raw unit each. An action makes a few such conversions (the deposit,
# the share mint, the balance fuse's valuation), so 10 bounds a sound one. The
# allowance is capped at 1 bps of totalAssets, so it never hides the loss of a
# near-empty vault or of an asset with few decimals.
_DUST_PER_ACTION = 10


@dataclass(frozen=True)
class PreflightFinding:
    check: PreflightCheck
    severity: Severity
    message: str


@dataclass(frozen=True)
class PreflightAction:
    """One action of the batch as the vault sees it: whether its fuse is
    registered, the market it reports and the fuse classes its selector fits."""

    index: int
    fuse: FuseAddress
    registered: bool
    market_id: MarketId | None
    candidates: tuple[str, ...]


@dataclass(frozen=True)
class PreflightSimulation:
    success: bool
    revert_reason: str | None
    gas_used: int
    total_assets_before: Amount | None
    total_assets_after: Amount | None


@dataclass(frozen=True)
class ExecutePreflight:
    vault: PlasmaVaultAddress
    chain_id: ChainId
    block_number: int
    sender: ChecksumAddress
    permission: CallPermission
    scheduled_at: int | None
    actions: tuple[PreflightAction, ...]
    findings: tuple[PreflightFinding, ...]
    simulation: PreflightSimulation | None

    @property
    def verdict(self) -> Verdict:
        worst = max((_RANK[f.severity] for f in self.findings), default=0)
        return next(v for v, rank in _RANK.items() if rank == worst)

    def raise_for_failure(self) -> None:
        """Raise `ExecutePreflightError` listing the critical findings, if any."""
        critical = [f.message for f in self.findings if f.severity == "critical"]
        if critical:
            raise ExecutePreflightError("; ".join(critical))


def parse_execute_actions(calldata: str | bytes) -> list[FuseAction]:
    """The actions of `PlasmaVault.execute` calldata given as bytes or hex (with
    or without ``0x``); raises ``ValueError`` for anything else, ``claimRewards``
    calldata included, and for an encoding the SDK would not produce (trailing
    bytes, non-canonical offsets): the preflight re-encodes the actions, so it
    checks only calldata it reproduces byte for byte."""
    if isinstance(calldata, str):
        digits = calldata.strip().removeprefix("0x").removeprefix("0X")
        try:
            calldata = bytes.fromhex(digits)
        except ValueError:
            raise ValueError("calldata is not hex") from None
    if bytes(calldata[:4]) != _EXECUTE_SELECTOR:
        raise ValueError("calldata is not a PlasmaVault.execute call")
    actions = decode_execute_calldata(calldata)
    canonical = FuseAction.encode_execute_payload(actions, "execute((address,bytes)[])")
    if canonical != bytes(calldata):
        raise ValueError("calldata is not canonically encoded; re-encode it")
    return actions


def _market_id_call(fuse: FuseAddress) -> Call[MarketId]:
    return Call(
        to=fuse, data=_MARKET_ID_SELECTOR, output_types=["uint256"], decoder=MarketId
    )


def _pinned(ctx: Web3Context) -> tuple[Web3Context, int, WitnessLog | None]:
    """``ctx`` pinned to the number of the block it names (a number, hash or tag
    such as ``finalized``), resolved once."""
    header = ctx.rpc.get_block(ctx.default_block)
    block = int(header["number"])
    log = witness_log(ctx.chain_id, block, int(header["timestamp"]))
    pinned = ctx.at_block(block)
    witness_batches(pinned, log)
    return pinned, block, log


def _inconsistent_block_findings(log: WitnessLog | None) -> list[PreflightFinding]:
    witness = log.report() if log else None
    if witness is None or witness.status != "differs":
        return []
    message = inconsistent_block_message(witness)
    return [PreflightFinding("inconsistent_block", "warning", message)]


def _permission_finding(
    sender: ChecksumAddress,
    permission: CallPermission,
    scheduled_at: int | None,
    now: int | None,
) -> list[PreflightFinding]:
    if permission.immediate:
        return []
    if permission.delay > 0:
        if scheduled_at and now is not None and scheduled_at <= now:
            return []
        state = (
            f"it is scheduled for {scheduled_at}, after this block ({now})"
            if scheduled_at
            else "no ready schedule exists for this calldata (absent, executed,"
            " cancelled or expired)"
        )
        return [
            PreflightFinding(
                "execute_permission",
                "critical",
                f"{sender} has an execution delay of {permission.delay}s and {state};"
                " a direct call reverts until the operation is scheduled and ready",
            )
        ]
    return [
        PreflightFinding(
            "execute_permission",
            "critical",
            f"{sender} may not call execute (no role, or the vault is closed):"
            " the call reverts AccessManagedUnauthorized",
        )
    ]


def _dependency_closure(
    ctx: Web3Context, vault: PlasmaVault, markets: set[MarketId]
) -> dict[MarketId, MarketId]:
    """Every market the balance dependency graph reaches from ``markets``,
    mapped to the touched market it was reached from (one batch per level)."""
    reached = {market: market for market in markets}
    frontier = sorted(markets)
    while frontier:
        batch: Multicall3Batch = Multicall3(ctx).batch()
        reads = [
            (m, batch.add(vault.get_dependency_balance_graph(m))) for m in frontier
        ]
        batch.run()
        frontier = []
        for market, dependencies in reads:
            for dependency in dependencies.value:
                # Like the vault, never follow market 0 or read its graph.
                if dependency != _NO_MARKET and dependency not in reached:
                    reached[dependency] = reached[market]
                    frontier.append(dependency)
    return reached


def _dependency_findings(
    reached: dict[MarketId, MarketId], balance_markets: set[MarketId]
) -> list[PreflightFinding]:
    return [
        PreflightFinding(
            "no_balance_fuse",
            "critical",
            f"market {market}, a balance dependency of market {origin}, has no"
            " balance fuse; execute reverts AddressEmptyCode after the actions",
        )
        for market, origin in sorted(reached.items())
        if market != origin and market not in balance_markets
    ]


def _action_findings(
    actions: Sequence[PreflightAction], balance_markets: set[MarketId]
) -> list[PreflightFinding]:
    findings: list[PreflightFinding] = []
    for action in actions:
        where = f"action {action.index} ({action.fuse})"
        if not action.registered:
            findings.append(
                PreflightFinding(
                    "fuse_not_registered",
                    "critical",
                    f"{where}: the fuse is not registered on the vault;"
                    " execute reverts UnsupportedFuse",
                )
            )
        if action.market_id is None:
            findings.append(
                PreflightFinding(
                    "fuse_market_unreadable",
                    "critical",
                    f"{where}: MARKET_ID() does not answer; execute reverts",
                )
            )
        elif action.market_id != _NO_MARKET and action.market_id not in balance_markets:
            findings.append(
                PreflightFinding(
                    "no_balance_fuse",
                    "critical",
                    f"{where}: market {action.market_id} has no balance fuse;"
                    " execute reverts AddressEmptyCode after the actions",
                )
            )
    return findings


def _whitelist_findings(
    ctx: Web3Context, actions: Sequence[PreflightAction]
) -> list[PreflightFinding]:
    fuses = {
        a.fuse: a.market_id
        for a in actions
        if a.market_id is not None and a.market_id != _NO_MARKET
    }
    if not fuses:
        return []
    try:
        whitelist = fuse_whitelist_for_chain(ctx.chain_id)
        if whitelist is None:
            return []
        check = check_fuses(ctx, whitelist, fuses)
    except FUSE_WHITELIST_READ_ERRORS as exc:
        return [
            PreflightFinding(
                "fuse_whitelist",
                "warning",
                f"the Fuse Whitelist could not be read ({type(exc).__name__});"
                " the batch's fuses were not checked against it",
            )
        ]
    return [
        PreflightFinding("fuse_whitelist", "warning", issue.message)
        for issue in fuse_whitelist_issues(check, fuses)
    ]


def _schedule(
    ctx: Web3Context,
    manager: AccessManagerAddress,
    sender: ChecksumAddress,
    vault: PlasmaVaultAddress,
    actions: Sequence[FuseAction],
    permission: CallPermission,
) -> tuple[int | None, int | None]:
    """When a delayed sender's operation for this exact calldata becomes ready,
    and the base block's time; ``(None, None)`` when no schedule applies."""
    if permission.immediate or permission.delay == 0:
        return None, None
    calldata = PlasmaVault(vault).execute(list(actions)).calldata
    operation = AccessManager.hash_operation(sender, vault, calldata)
    scheduled = AccessManager(manager).get_schedule(operation).call(ctx)
    now = ctx.rpc.get_block(ctx.default_block)["timestamp"]
    return int(scheduled), int(now)


_SIMULATION_SKIPPED = PreflightFinding(
    "simulation_skipped",
    "warning",
    "the batch was not simulated: only the static checks ran",
)


def _validate_drop_bps(max_total_assets_drop_bps: int) -> None:
    if isinstance(max_total_assets_drop_bps, bool) or not isinstance(
        max_total_assets_drop_bps, int
    ):
        raise TypeError(
            "max_total_assets_drop_bps must be an int,"
            f" not {type(max_total_assets_drop_bps).__name__}"
        )
    if not 0 <= max_total_assets_drop_bps <= _BPS:
        raise ValueError(
            f"max_total_assets_drop_bps must be an integer from 0 to {_BPS},"
            f" got {max_total_assets_drop_bps!r}"
        )


def _total_assets_findings(
    simulation: PreflightSimulation, max_drop_bps: int, action_count: int
) -> list[PreflightFinding]:
    before, after = simulation.total_assets_before, simulation.total_assets_after
    if before is None or after is None:
        return [
            PreflightFinding(
                "total_assets_unreadable",
                "warning",
                "totalAssets could not be read around the batch:"
                " the drop was not checked",
            )
        ]
    drop = before - after
    dust = min(_DUST_PER_ACTION * action_count, before // _BPS)
    if drop <= dust or drop * _BPS <= before * max_drop_bps:
        return []
    return [
        PreflightFinding(
            "total_assets_dropped",
            "warning",
            f"the batch lowers totalAssets from {before} to {after} (by {drop}"
            f" raw units of the asset), over the tolerance of {max_drop_bps} bps"
            f" and the rounding allowance of {dust} raw units"
            f" ({_DUST_PER_ACTION} per action, at most 1 bps of totalAssets)"
            "; the after read includes the balance refresh of the touched"
            " markets, so a loss accrued before the batch shows up here too,"
            " and gains accrued before it offset a loss the batch causes",
        )
    ]


def _unavailable_finding(error: RpcError) -> PreflightFinding:
    # The class and code only: an RPC error's text can carry the provider URL.
    if isinstance(error, RpcMethodUnavailableError):
        reason = "the provider does not support eth_simulateV1"
    else:
        what = type(error).__name__
        if isinstance(error, RpcResponseError):
            what += f", code {error.code}"
        reason = (
            f"the eth_simulateV1 probe failed ({what}), so the provider may not"
            " support it"
        )
    return PreflightFinding(
        "simulation_unavailable", "warning", f"{reason}: the batch was not run"
    )


def _total_assets(observation: SimulationObservation[Amount]) -> Amount | None:
    """The observed ``totalAssets``, ``None`` when the read reverted or returned
    no decodable value."""
    try:
        return observation.value
    except (SimulationError, EmptyCallResultError, DecodingError):
        return None


def _simulate(
    ctx: Web3Context,
    vault: PlasmaVault,
    actions: Sequence[FuseAction],
    sender: ChecksumAddress,
    block: int,
    max_drop_bps: int,
) -> tuple[PreflightSimulation | None, list[PreflightFinding]]:
    error = simulate_v1_probe_error(ctx.rpc)
    if error is not None:
        return None, [_unavailable_finding(error)]
    # The block is the parent: the batch runs in a new block on top of it.
    simulator = VaultSimulator(ctx.rpc, vault=vault.address, alpha=sender, block=block)
    before = simulator.observe(vault.total_assets(), label="totalAssets before")
    simulator.execute(list(actions))
    after = simulator.observe(vault.total_assets(), label="totalAssets after")
    result = simulator.run()
    simulation = PreflightSimulation(
        success=result.success,
        revert_reason=result.revert_reason,
        gas_used=result.gas_used,
        total_assets_before=_total_assets(before),
        total_assets_after=_total_assets(after),
    )
    if result.success:
        return simulation, _total_assets_findings(
            simulation, max_drop_bps, len(actions)
        )
    return simulation, [_revert_finding(ctx, result)]


def _precompile_probe_failure(ctx: Web3Context) -> str | None:
    """Why the HyperCore precompiles fail an ``eth_call``, or ``None`` when
    they answer.

    The probe is the L1 block number read, under the gas ``HyperCoreLib``
    gives each read: it takes no input, so a revert, running out of gas or an
    answer that is not one ``uint64`` means the precompiles are unavailable.
    Any other RPC or transport error means the probe could not run, which says
    nothing about them. It runs at the chain head, whatever the base block: a
    precompile reads live Core state at any block, and a node refuses the read
    at a block about a hundred behind its head."""
    probe = HyperCoreReader().l1_block_number()
    try:
        answer = ctx.rpc.call(
            {"to": probe.to, "data": probe.data, "gas": _PROBE_GAS},
            block="latest",
        )
    except ContractRevertError:
        return _PRECOMPILES_UNANSWERED
    except RpcError as exc:
        if "out of gas" in str(exc).lower():
            return _PRECOMPILES_UNANSWERED
        return _probe_not_run(exc)
    except _PROBE_ERRORS as exc:
        return _probe_not_run(exc)
    if len(answer) != 32:
        return _PRECOMPILES_UNANSWERED
    try:
        probe.decode(answer)
    except DecodingError:
        return _PRECOMPILES_UNANSWERED
    return None


def _probe_not_run(exc: Exception) -> str:
    # The class only: an RPC error's text can carry the provider URL.
    return (
        "the probe of the HyperCore precompiles could not run"
        f" ({type(exc).__name__}), so they may be unavailable"
    )


def _is_hyperevm_precompile_revert(
    execute: SimulatedCallResult | None, chain_id: ChainId
) -> TypeGuard[SimulatedCallResult]:
    return (
        chain_id == HYPEREVM_CHAIN_ID
        and execute is not None
        and bytes(execute.return_data[:4]) == _PRECOMPILE_FAILED_SELECTOR
    )


def _revert_finding(ctx: Web3Context, result: SimulationResult) -> PreflightFinding:
    # The execute is the run's only unlabeled call. eth_simulateV1 cannot run the
    # HyperCore precompiles, so on HyperEVM a run that reverts in one is
    # inconclusive while they answer an eth_call; elsewhere they do not exist
    # and the revert is real.
    execute = next((call for call in result.failed_calls if call.label is None), None)
    reverts = f"the batch reverts: {result.revert_reason or 'no reason returned'}"
    if not _is_hyperevm_precompile_revert(execute, ctx.chain_id):
        return PreflightFinding("simulation_failed", "critical", reverts)
    failure = _precompile_probe_failure(ctx)
    if failure is not None:
        return PreflightFinding(
            "simulation_failed", "critical", f"{reverts}; {failure}"
        )
    return PreflightFinding(
        "simulation_inconclusive",
        "warning",
        "the simulation is inconclusive: the batch reverted in a HyperCore"
        f" precompile, which eth_simulateV1 cannot run ({execute.revert_reason});"
        " the precompiles answer an eth_call, but a read that fails on its input"
        " reverts the same way",
    )


def preflight_execute(
    ctx: Web3Context,
    vault: PlasmaVaultAddress,
    actions: Sequence[FuseAction],
    *,
    sender: ChecksumAddress,
    simulate: bool = True,
    fuse_whitelist: bool = True,
    max_total_assets_drop_bps: int = 0,
) -> ExecutePreflight:
    """Check ``actions`` as ``sender``'s `PlasmaVault.execute` on the state of one
    base block: the one ``ctx.default_block`` names (a number, hash or tag),
    resolved once.

    The static checks take a few Multicall3 batches (one per dependency-graph
    level), the ``canCall`` read, the balance-fuse storage reads and, for a
    caller with an execution delay, the schedule of this exact calldata;
    ``simulate`` adds a capability probe and one ``eth_simulateV1`` request;
    without it, a ``simulation_skipped`` warning says the batch was not simulated.
    On HyperEVM, a revert of a HyperCore precompile
    (``HyperCorePrecompileFailed``), which ``eth_simulateV1`` cannot run, costs
    one more ``eth_call`` at the chain head: an argument-free precompile read
    under the gas ``HyperCoreLib`` gives each read. When it answers, the revert is a
    ``simulation_inconclusive`` warning (a read that fails on its input reverts
    the same way); when it does not answer or cannot run (an RPC or transport
    error), and on any other chain, the revert is a critical
    ``simulation_failed``, like every other revert.
    A run that succeeds is checked for a lower ``totalAssets``: a
    ``total_assets_dropped`` warning when it falls by more than
    ``max_total_assets_drop_bps`` basis points (0 to 10000; 10000 flags no drop)
    and by more than 10 raw units per top-level action, the rounding of a sound
    deposit (the actions a flash loan nests count as one). That allowance is at
    most 1 basis point of ``totalAssets`` before the batch, so a vault under
    10000 raw units gets none.
    A ``total_assets_unreadable`` warning says either read failed. The after
    read includes the balance refresh of the touched markets, so a loss
    accrued before the batch counts as a drop too, and gains accrued before
    it offset a loss the batch causes: a loss smaller than those gains raises
    no warning. ``total_assets_dropped`` is a warning, so ``raise_for_failure``
    and any gate on critical findings let the batch through: a caller that must
    refuse a batch losing ``totalAssets`` checks for that finding too.
    ``fuse_whitelist`` adds a warning for each fuse of the batch that is not
    active in the chain's Fuse Whitelist (the ``ipor-abi`` registry plus two
    Multicall3 batches); a failure to read it is a warning too. Read-only.
    """
    actions = list(actions)
    if not actions:
        raise ValueError("preflight needs at least one action")
    _validate_drop_bps(max_total_assets_drop_bps)
    ctx, block, log = _pinned(ctx)
    plasma_vault = PlasmaVault(vault)
    batch = Multicall3(ctx).batch()
    manager = batch.add(plasma_vault.get_access_manager_address())
    fuses = batch.add(plasma_vault.get_fuses())
    unique = list(dict.fromkeys(action.fuse for action in actions))
    markets = {fuse: batch.try_add(_market_id_call(fuse)) for fuse in unique}
    batch.run()
    permission = (
        AccessManager(manager.value)
        .can_call(sender, vault, _EXECUTE_SELECTOR)
        .call(ctx)
    )
    scheduled_at, now = _schedule(
        ctx, manager.value, sender, vault, actions, permission
    )
    balance_markets = {bf.market_id for bf in plasma_vault.read_balance_fuses(ctx)}
    registered = set(fuses.value)
    preflight_actions = tuple(
        PreflightAction(
            index=index,
            fuse=action.fuse,
            registered=action.fuse in registered,
            market_id=markets[action.fuse].value,
            candidates=tuple(cls.__name__ for cls in fuse_classes_for(action)),
        )
        for index, action in enumerate(actions)
    )
    touched = {
        a.market_id
        for a in preflight_actions
        if a.market_id is not None and a.market_id != _NO_MARKET
    }
    findings = (
        _permission_finding(sender, permission, scheduled_at, now)
        + _action_findings(preflight_actions, balance_markets)
        + _dependency_findings(
            _dependency_closure(ctx, plasma_vault, touched), balance_markets
        )
        + (_whitelist_findings(ctx, preflight_actions) if fuse_whitelist else [])
    )
    findings += _inconsistent_block_findings(log)
    simulation, simulated = (
        _simulate(ctx, plasma_vault, actions, sender, block, max_total_assets_drop_bps)
        if simulate
        else (None, [_SIMULATION_SKIPPED])
    )
    return ExecutePreflight(
        vault=vault,
        chain_id=ctx.chain_id,
        block_number=block,
        sender=sender,
        permission=permission,
        scheduled_at=scheduled_at,
        actions=preflight_actions,
        findings=tuple(findings + simulated),
        simulation=simulation,
    )


# ── The document shared by `fusion vault preflight --json` and MCP ──────────


class PreflightFindingJson(TypedDict):
    check: PreflightCheck
    severity: Severity
    message: str


class PreflightActionJson(TypedDict):
    index: int
    fuse: FuseAddress
    registered: bool
    market_id: MarketId | None
    candidates: list[str]


class PreflightSimulationJson(TypedDict):
    success: bool
    revert_reason: str | None
    gas_used: int
    total_assets_before: Amount | None
    total_assets_after: Amount | None


class ExecutePreflightJson(TypedDict):
    vault: PlasmaVaultAddress
    chain_id: ChainId
    block_number: int
    sender: ChecksumAddress
    verdict: Verdict
    execute_immediate: bool
    execute_delay: int
    execute_scheduled_at: int | None
    actions: list[PreflightActionJson]
    findings: list[PreflightFindingJson]
    simulation: PreflightSimulationJson | None


def build_execute_preflight_json(preflight: ExecutePreflight) -> ExecutePreflightJson:
    """Amounts are raw on-chain integers in the underlying asset's decimals."""
    simulation = preflight.simulation
    return ExecutePreflightJson(
        vault=preflight.vault,
        chain_id=preflight.chain_id,
        block_number=preflight.block_number,
        sender=preflight.sender,
        verdict=preflight.verdict,
        execute_immediate=preflight.permission.immediate,
        execute_delay=int(preflight.permission.delay),
        execute_scheduled_at=preflight.scheduled_at,
        actions=[
            PreflightActionJson(
                index=a.index,
                fuse=a.fuse,
                registered=a.registered,
                market_id=a.market_id,
                candidates=list(a.candidates),
            )
            for a in preflight.actions
        ],
        findings=[
            PreflightFindingJson(check=f.check, severity=f.severity, message=f.message)
            for f in preflight.findings
        ],
        simulation=None
        if simulation is None
        else PreflightSimulationJson(
            success=simulation.success,
            revert_reason=simulation.revert_reason,
            gas_used=simulation.gas_used,
            total_assets_before=simulation.total_assets_before,
            total_assets_after=simulation.total_assets_after,
        ),
    )
