"""Discovery: what a crosschain vault is made of, on chain.

``discover_deployment`` reads the vault's CROSSCHAIN market grants: every
``EXECUTOR`` substrate is an executor (its transport detected the way the
fuses detect it, its fuse candidates found on the vault by market id and
``enter`` selector, and its served spokes limited to chains with a
``REMOTE_VAULT`` grant whose ``hasDispatcher`` is true), every ``REMOTE_VAULT``
substrate a spoke vault a command may target. An executor of an unknown
transport, of another vault or without one fuse per role is reported as such,
not refused: the refusal comes when a lane, and so a transaction, is built.
``open_lanes`` turns a deployment into one ``CrosschainLane`` per executor and
spoke; ``open_lane`` does it for one executor address. ``LANES`` is the only
place that knows the concrete lane classes: a new transport is a new subpackage
plus one entry.

A substrate that does not read as a grant, and any lane that cannot be built,
raise ``CrosschainDiscoveryError``; ``ValueError`` is kept for a bad argument (a
transport kind with no lane). A node error propagates.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import astuple, dataclass, fields, replace
from typing import TypeVar

from eth_abi.exceptions import DecodingError
from eth_typing import ChecksumAddress
from eth_utils import function_signature_to_4byte_selector, to_checksum_address

from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.contract import Call
from ipor_fusion.core.plasma_vault import PlasmaVault
from ipor_fusion.crosschain.ccip.contracts import CcipCrosschainExecutor
from ipor_fusion.crosschain.ccip.lane import CcipLane
from ipor_fusion.crosschain.contracts import CrosschainExecutor
from ipor_fusion.crosschain.fuses.base import (
    CrosschainSubstrateLib,
    CrosschainSubstrateType,
)
from ipor_fusion.crosschain.lane import CrosschainLane, LaneFuses
from ipor_fusion.crosschain.messages import CrosschainTransportKind
from ipor_fusion.crosschain.stargate.contracts import StargateCrosschainExecutor
from ipor_fusion.crosschain.stargate.lane import StargateLane
from ipor_fusion.errors import (
    ContractRevertError,
    CrosschainDiscoveryError,
    EmptyCallResultError,
    RpcResponseError,
)
from ipor_fusion.types import (
    ZERO_ADDRESS,
    ChainId,
    FuseAddress,
    MarketId,
    PlasmaVaultAddress,
)

T = TypeVar("T")

_logger = logging.getLogger(__name__)

#: The lane class of every supported transport.
LANES: dict[CrosschainTransportKind, type[CrosschainLane]] = {
    StargateLane.transport_kind: StargateLane,
    CcipLane.transport_kind: CcipLane,
}


def _lane_class(transport_kind: CrosschainTransportKind) -> type[CrosschainLane]:
    try:
        return LANES[transport_kind]
    except KeyError:
        raise ValueError(f"unsupported transport {transport_kind.name}") from None


#: Ways the EVM stops a call that some nodes report as a plain error instead of
#: a revert, lowercase without spaces (Geth and its forks, Anvil).
_HALTS = (
    "invalidopcode",
    "invalidfeopcode",
    "opcodenotfound",
    "invalidjump",
    "stackunderflow",
)


def _probe(call: Call[T], ctx: Web3Context) -> T | None:
    """What ``call`` answers, ``None`` when the contract does not answer it: it
    reverts or halts, returns nothing or returns a value the type rejects. Any
    other error of the node, a rate limit for one, says nothing about the
    contract and propagates."""
    try:
        return call.call(ctx)
    except (ContractRevertError, EmptyCallResultError, DecodingError, ValueError):
        return None
    except RpcResponseError as exc:
        message = exc.message.lower().replace(" ", "")
        if not any(halt in message for halt in _HALTS):
            raise
        return None


def detect_transport(
    ctx: Web3Context, executor: ChecksumAddress
) -> CrosschainTransportKind:
    """Which transport an executor speaks, the way the fuses decide it: a CCIP
    executor reports ``transportKind()``, a Stargate executor exposes a
    non-zero ``STARGATE_POOL()`` and no ``transportKind()``."""
    # Read as a plain word: a kind this SDK does not name is still an answer,
    # and must not fall through to the Stargate check.
    reported = _probe(
        replace(
            CcipCrosschainExecutor(executor).transport_kind(),
            output_types=("uint256",),
            decoder=None,
        ),
        ctx,
    )
    if reported is not None:
        for transport_kind in LANES:
            if transport_kind == reported:
                return transport_kind
        name = next(
            (k.name for k in CrosschainTransportKind if k == reported), str(reported)
        )
        raise CrosschainDiscoveryError(
            f"{executor} reports transportKind {name}, which has no lane"
        )
    pool = _probe(StargateCrosschainExecutor(executor).stargate_pool(), ctx)
    if pool is not None and pool != ZERO_ADDRESS:
        return CrosschainTransportKind.STARGATE_LAYERZERO
    raise CrosschainDiscoveryError(
        f"{executor} is not a crosschain executor of a known transport"
    )


@dataclass(frozen=True)
class LaneFuseCandidates:
    """Every fuse on a vault that qualifies for each role of one transport's
    lane, in the vault's order. A lane needs exactly one per role."""

    supply: tuple[FuseAddress, ...]
    command: tuple[FuseAddress, ...]
    claim: tuple[FuseAddress, ...]

    def unambiguous(self) -> LaneFuses | None:
        """The lane's fuses when every role has exactly one candidate."""
        supply, command, claim = astuple(self)
        if len(supply) == len(command) == len(claim) == 1:
            return LaneFuses(supply[0], command[0], claim[0])
        return None

    def problems(self, market_id: MarketId) -> tuple[str, ...]:
        """Why ``unambiguous`` answers ``None``: the roles with no fuse, and
        the candidates of every role with more than one."""
        roles = {f.name: getattr(self, f.name) for f in fields(self)}
        missing = [role for role, found in roles.items() if not found]
        problems = (
            [f"no {', '.join(missing)} fuse on market {market_id}"] if missing else []
        )
        problems += [
            f"ambiguous {role} fuse on market {market_id}: {', '.join(found)}"
            for role, found in roles.items()
            if len(found) > 1
        ]
        return tuple(problems)


def _market_fuses(
    ctx: Web3Context, fuses: Iterable[FuseAddress], market_id: MarketId
) -> dict[FuseAddress, bytes]:
    """The bytecode of each fuse whose ``MARKET_ID()`` is ``market_id``."""
    return {
        fuse: bytes(ctx.rpc.get_code(fuse, block=ctx.default_block))
        for fuse in fuses
        if _probe(_market_id_call(fuse), ctx) == market_id
    }


def _candidates(
    market_fuses: Mapping[FuseAddress, bytes], transport_kind: CrosschainTransportKind
) -> LaneFuseCandidates:
    lane_cls = _lane_class(transport_kind)

    def serving(signature: str) -> tuple[FuseAddress, ...]:
        selector = function_signature_to_4byte_selector(signature)
        return tuple(fuse for fuse, code in market_fuses.items() if selector in code)

    return LaneFuseCandidates(
        supply=serving(lane_cls.supply_fuse_cls._ENTER),
        command=serving(lane_cls.command_fuse_cls._ENTER),
        claim=serving("enter((address,uint256))"),
    )


def discover_lane_fuses(
    ctx: Web3Context,
    fuses: Iterable[FuseAddress],
    transport_kind: CrosschainTransportKind,
    market_id: MarketId,
) -> LaneFuses:
    """Pick this transport's supply and command fuse and the claim fuse out of
    a vault's fuse list: a fuse qualifies by ``MARKET_ID()`` (other markets
    share ``enter`` shapes, ERC-4626 supply for instance) and then by the
    ``enter`` selector present in its bytecode. Raises, listing the candidates,
    unless each role has exactly one."""
    _lane_class(transport_kind)
    candidates = _candidates(_market_fuses(ctx, fuses, market_id), transport_kind)
    found = candidates.unambiguous()
    if found is None:
        raise CrosschainDiscoveryError("; ".join(candidates.problems(market_id)))
    return found


def _market_id_call(fuse: ChecksumAddress) -> Call[int]:
    return Call(
        to=fuse,
        data=function_signature_to_4byte_selector("MARKET_ID()"),
        output_types=["uint256"],
    )


@dataclass(frozen=True)
class CrosschainExecutorInfo:
    """One executor granted on the vault's crosschain market. ``None`` is what
    could not be read or decided; ``problems`` says why."""

    address: ChecksumAddress
    #: The vault whose grant this is.
    vault: PlasmaVaultAddress
    market_id: MarketId
    #: ``MANAGER()``; a lane is built only when it is ``vault``.
    manager: PlasmaVaultAddress | None
    #: ``None``: not a transport this SDK knows.
    transport_kind: CrosschainTransportKind | None
    asset: ChecksumAddress | None
    factory: ChecksumAddress | None
    #: Set only for a known transport, ``vault`` as manager and one fuse per role.
    fuses: LaneFuses | None
    #: ``None``: not searched, the transport being unknown.
    fuse_candidates: LaneFuseCandidates | None
    balance_proposer: ChecksumAddress | None
    balance_approver: ChecksumAddress | None
    #: Spoke chains with both a REMOTE_VAULT grant and a registered dispatcher.
    spoke_chain_ids: tuple[ChainId, ...]
    #: Getters the executor did not answer.
    unread: tuple[str, ...]

    @property
    def problems(self) -> tuple[str, ...]:
        """Everything unknown, unread or ambiguous about this executor."""
        problems = []
        if self.transport_kind is None:
            problems.append("unknown transport")
        if self.manager is not None and self.manager != self.vault:
            problems.append(f"managed by {self.manager}, not {self.vault}")
        if self.fuse_candidates is not None:
            problems.extend(self.fuse_candidates.problems(self.market_id))
        if self.unread:
            problems.append(f"not answered: {', '.join(self.unread)}")
        return tuple(problems)


@dataclass(frozen=True)
class CrosschainDeployment:
    """A hub vault's crosschain market as granted on chain."""

    vault: PlasmaVaultAddress
    market_id: MarketId
    executors: tuple[CrosschainExecutorInfo, ...]
    #: Spoke vaults a command may target, per spoke chain.
    remote_vaults: Mapping[ChainId, tuple[ChecksumAddress, ...]]

    @property
    def spoke_chain_ids(self) -> tuple[ChainId, ...]:
        return tuple(sorted(self.remote_vaults))

    def executor(
        self, transport_kind: CrosschainTransportKind
    ) -> CrosschainExecutorInfo:
        """The one executor of ``transport_kind`` this vault manages; raises
        when there is none or more than one."""
        found = [
            e
            for e in self.executors
            if e.transport_kind == transport_kind and e.manager == self.vault
        ]
        if len(found) != 1:
            raise CrosschainDiscoveryError(
                f"{len(found)} {transport_kind.name} executors on market "
                f"{self.market_id} of {self.vault}"
            )
        return found[0]


def discover_deployment(
    hub_ctx: Web3Context, vault: PlasmaVaultAddress, market_id: MarketId
) -> CrosschainDeployment:
    """Read ``vault``'s crosschain market: its executors (manager, transport,
    factory, fuse candidates, attestation keys, spokes served) and the remote
    vaults per spoke. Every granted address is in the result once."""
    plasma_vault = PlasmaVault(vault)
    executors, remote_vaults = _read_grants(hub_ctx, plasma_vault, market_id)
    transports = {address: _transport_of(hub_ctx, address) for address in executors}
    market_fuses: dict[FuseAddress, bytes] = {}
    if any(kind is not None for kind in transports.values()):
        fuses = plasma_vault.get_fuses().call(hub_ctx)
        market_fuses = _market_fuses(hub_ctx, fuses, market_id)
    return CrosschainDeployment(
        vault=vault,
        market_id=market_id,
        executors=tuple(
            _executor_info(
                hub_ctx,
                address,
                vault=vault,
                market_id=market_id,
                transport_kind=kind,
                market_fuses=market_fuses,
                spokes=sorted(remote_vaults),
            )
            for address, kind in transports.items()
        ),
        remote_vaults=remote_vaults,
    )


def _read_grants(
    hub_ctx: Web3Context, plasma_vault: PlasmaVault, market_id: MarketId
) -> tuple[list[ChecksumAddress], dict[ChainId, tuple[ChecksumAddress, ...]]]:
    """The executors and the remote vaults per spoke granted on ``market_id``."""
    executors: dict[ChecksumAddress, None] = {}
    remote_vaults: dict[ChainId, dict[ChecksumAddress, None]] = {}
    for raw in plasma_vault.get_market_substrates(market_id).call(hub_ctx):
        raw_bytes = bytes(raw)
        try:
            substrate = CrosschainSubstrateLib.bytes32_to_substrate(raw_bytes)
        except ValueError as exc:
            raise CrosschainDiscoveryError(
                f"substrate {raw_bytes.hex()} on market {market_id} does not "
                f"decode: {exc}"
            ) from exc
        if substrate.substrate_type == CrosschainSubstrateType.EXECUTOR:
            if substrate.chain_id != 0:
                raise CrosschainDiscoveryError(
                    f"executor substrate {raw_bytes.hex()} on market {market_id} "
                    f"has nonzero chain id {substrate.chain_id}"
                )
            executors[substrate.substrate_address] = None
        elif substrate.substrate_type == CrosschainSubstrateType.REMOTE_VAULT:
            if substrate.chain_id == 0:
                raise CrosschainDiscoveryError(
                    f"remote vault substrate {raw_bytes.hex()} on market "
                    f"{market_id} has zero chain id"
                )
            remote_vaults.setdefault(substrate.chain_id, {})[
                substrate.substrate_address
            ] = None
        else:
            raise CrosschainDiscoveryError(
                f"substrate {raw_bytes.hex()} on market {market_id} has type "
                f"{substrate.substrate_type.name}"
            )
    return list(executors), {cid: tuple(v) for cid, v in remote_vaults.items()}


def _transport_of(
    ctx: Web3Context, executor: ChecksumAddress
) -> CrosschainTransportKind | None:
    try:
        return detect_transport(ctx, executor)
    except CrosschainDiscoveryError:
        return None


def _executor_info(
    hub_ctx: Web3Context,
    address: ChecksumAddress,
    *,
    vault: PlasmaVaultAddress,
    market_id: MarketId,
    transport_kind: CrosschainTransportKind | None,
    market_fuses: Mapping[FuseAddress, bytes],
    spokes: list[ChainId],
) -> CrosschainExecutorInfo:
    wrapper = CrosschainExecutor(address)
    unread: dict[str, None] = {}

    def read(call: Call[T], name: str) -> T | None:
        answer = _probe(call, hub_ctx)
        if answer is None:
            unread[name] = None
        return answer

    manager = read(wrapper.manager(), "MANAGER()")
    candidates = (
        None if transport_kind is None else _candidates(market_fuses, transport_kind)
    )
    fuses = None
    if candidates is not None and manager == vault:
        fuses = candidates.unambiguous()
    asset = read(wrapper.asset(), "ASSET()")
    factory = read(wrapper.factory(), "FACTORY()")
    proposer = read(wrapper.balance_proposer(), "BALANCE_PROPOSER()")
    approver = read(wrapper.balance_approver(), "BALANCE_APPROVER()")
    served = tuple(
        chain_id
        for chain_id in spokes
        if read(wrapper.has_dispatcher(chain_id), "hasDispatcher(uint256)")
    )
    return CrosschainExecutorInfo(
        address=address,
        vault=vault,
        market_id=market_id,
        manager=manager,
        transport_kind=transport_kind,
        asset=asset,
        factory=factory,
        fuses=fuses,
        fuse_candidates=candidates,
        balance_proposer=proposer,
        balance_approver=approver,
        spoke_chain_ids=served,
        unread=tuple(unread),
    )


def open_lane(
    hub_ctx: Web3Context,
    spoke_ctx: Web3Context,
    *,
    executor: ChecksumAddress,
    market_id: MarketId,
    fuses: LaneFuses | None = None,
) -> CrosschainLane:
    """Build the lane for ``executor`` towards ``spoke_ctx``'s chain: detect
    the transport, wrap both sides and, unless ``fuses`` is given, find the
    fuses on the executor's vault (its ``MANAGER``) under ``market_id``. An
    unknown transport raises, and so does a role without exactly one fuse."""
    transport_kind = detect_transport(hub_ctx, executor)
    if fuses is None:
        vault = CrosschainExecutor(executor).manager().call(hub_ctx)
        fuses = discover_lane_fuses(
            hub_ctx,
            PlasmaVault(vault).get_fuses().call(hub_ctx),
            transport_kind,
            market_id,
        )
    return _lane_class(transport_kind).open(
        hub_ctx, spoke_ctx, executor=executor, fuses=fuses
    )


def open_lanes(
    hub_ctx: Web3Context,
    spoke_ctxs: Mapping[ChainId, Web3Context],
    *,
    deployment: CrosschainDeployment,
    fuses: Mapping[ChecksumAddress, LaneFuses] | None = None,
) -> list[CrosschainLane]:
    """One lane per executor and per spoke it serves, for the spokes a context
    is given for. ``fuses`` chooses them per executor address.

    An executor of an unknown transport or of another vault never gets a lane:
    it is skipped with a warning and stays in ``deployment.executors``. Naming
    fuses for one, or for an address the deployment does not list, raises, as
    does an executor of this vault that would get a lane but has neither exactly
    one fuse per role nor an entry in ``fuses``."""
    chosen = {to_checksum_address(a): f for a, f in (fuses or {}).items()}
    usable = {
        info.address: (info, _lane_class(info.transport_kind))
        for info in deployment.executors
        if info.transport_kind is not None and info.manager == deployment.vault
    }
    refused = sorted(set(chosen) - set(usable))
    if refused:
        raise CrosschainDiscoveryError(
            f"fuses given for {', '.join(refused)}: not an executor of a known "
            f"transport managed by {deployment.vault}"
        )
    for info in deployment.executors:
        if info.address not in usable or "hasDispatcher(uint256)" in info.unread:
            _logger.warning(
                "no lane for executor %s: %s", info.address, "; ".join(info.problems)
            )
    planned = []
    for info, lane_cls in usable.values():
        chain_ids = [c for c in info.spoke_chain_ids if c in spoke_ctxs]
        if not chain_ids:
            continue
        lane_fuses = chosen.get(info.address, info.fuses)
        if lane_fuses is None:
            raise CrosschainDiscoveryError(
                f"executor {info.address}: {'; '.join(info.problems)}; "
                "name its fuses in open_lanes(fuses=...)"
            )
        planned += [(lane_cls, info.address, c, lane_fuses) for c in chain_ids]
    return [
        lane_cls.open(hub_ctx, spoke_ctxs[chain_id], executor=address, fuses=lane_fuses)
        for lane_cls, address, chain_id, lane_fuses in planned
    ]
