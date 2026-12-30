"""Shared wrappers of the crosschain executors, dispatchers and factories.

One class per contract, one method per Solidity function (snake_case, same
parameter names), returning a ``Call`` like every other wrapper. The bases
here hold the surface both transports share; ``stargate.contracts`` and
``ccip.contracts`` add what each transport exposes on top. Manager-only
executor functions (``sendAssetToDispatcher``, ``sendCommandToDispatcher``,
``registerChain``, ...) are deliberately absent: the executor's ``MANAGER`` is
the PlasmaVault, so those are reachable only through the fuses in
``ipor_fusion.crosschain.fuses``.
"""

from __future__ import annotations

import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, auto

from eth_typing import ChecksumAddress
from eth_utils import to_checksum_address

from ipor_fusion.core.contract import Call, ContractWrapper
from ipor_fusion.crosschain.messages import CommandStatus
from ipor_fusion.errors import UnsupportedContractVersionError
from ipor_fusion.types import (
    Amount,
    AssetId,
    ChainId,
    CommandId,
    Decimals,
    Period,
    PlasmaVaultAddress,
    PositionSetHash,
    ProposalId,
    Timestamp,
)


@dataclass(frozen=True, slots=True)
class BalanceObservation:
    """``ICrosschainExecutor.BalanceObservation``: a settled-remote-balance
    attestation for one chain, in the executor's local asset decimals.
    ``state_version`` must equal the executor's acknowledged frontier for
    the chain, ``remote_timestamp`` must be at most ``STALENESS_MAX`` old and
    ``expiry`` must leave at least ``MIN_PROPOSAL_APPROVAL_WINDOW`` (15 min)."""

    chain_id: ChainId
    settled_balance: Amount
    state_version: int
    remote_block: int
    remote_timestamp: Timestamp
    expiry: Timestamp
    tracked_position_set_hash: PositionSetHash

    def as_tuple(
        self,
    ) -> tuple[ChainId, Amount, int, int, Timestamp, Timestamp, PositionSetHash]:
        return (
            self.chain_id,
            self.settled_balance,
            self.state_version,
            self.remote_block,
            self.remote_timestamp,
            self.expiry,
            self.tracked_position_set_hash,
        )


def _address(value: str) -> ChecksumAddress:
    return to_checksum_address(value)


def _address_list(values: Sequence[str]) -> list[ChecksumAddress]:
    return [to_checksum_address(v) for v in values]


class CrosschainExecutor(ContractWrapper):
    """Read surface shared by both executor transports, plus the attestation
    approve and the claim (``claimAsset`` is manager-only: use
    ``CrosschainClaimFuse`` from the vault; the wrapper is for previews)."""

    def manager(self) -> Call[PlasmaVaultAddress]:
        """The hub Plasma Vault this executor serves."""
        return self._view(
            "MANAGER()",
            output_types=["address"],
            decoder=lambda value: PlasmaVaultAddress(_address(value)),
        )

    def asset(self) -> Call[ChecksumAddress]:
        return self._view("ASSET()", output_types=["address"], decoder=_address)

    def asset_id(self) -> Call[AssetId]:
        return self._view(
            "ASSET_ID()", output_types=["bytes32"], decoder=lambda v: AssetId(bytes(v))
        )

    def factory(self) -> Call[ChecksumAddress]:
        return self._view("FACTORY()", output_types=["address"], decoder=_address)

    def admin(self) -> Call[ChecksumAddress]:
        return self._view("ADMIN()", output_types=["address"], decoder=_address)

    def balance_proposer(self) -> Call[ChecksumAddress]:
        return self._view(
            "BALANCE_PROPOSER()", output_types=["address"], decoder=_address
        )

    def balance_approver(self) -> Call[ChecksumAddress]:
        return self._view(
            "BALANCE_APPROVER()", output_types=["address"], decoder=_address
        )

    def big_change_bps(self) -> Call[int]:
        return self._view("BIG_CHANGE_BPS()", output_types=["uint256"])

    def min_update_interval(self) -> Call[Period]:
        return self._view(
            "MIN_UPDATE_INTERVAL()", output_types=["uint256"], decoder=Period
        )

    def transfer_staleness_max(self) -> Call[Period]:
        return self._view(
            "TRANSFER_STALENESS_MAX()", output_types=["uint256"], decoder=Period
        )

    def local_decimals(self) -> Call[Decimals]:
        return self._view("LOCAL_DECIMALS()", output_types=["uint8"], decoder=Decimals)

    def shared_decimals(self) -> Call[Decimals]:
        return self._view("SHARED_DECIMALS()", output_types=["uint8"], decoder=Decimals)

    def get_balance(self) -> Call[Amount]:
        """Fail-closed aggregate NAV in local asset decimals: idle plus every
        chain's settled and in-flight buckets. Reverts while a chain with
        exposure is blocked or stale."""
        return self._view("getBalance()", output_types=["uint256"], decoder=Amount)

    def get_balance_by_chain(self, chain_id: ChainId) -> Call[Amount]:
        return self._view(
            "getBalanceByChain(uint256)",
            chain_id,
            output_types=["uint256"],
            decoder=Amount,
        )

    def idle_ledger(self) -> Call[Amount]:
        return self._view("idleLedger()", output_types=["uint256"], decoder=Amount)

    def settled_remote_balance(self, chain_id: ChainId) -> Call[Amount]:
        return self._view(
            "settledRemoteBalance(uint256)",
            chain_id,
            output_types=["uint256"],
            decoder=Amount,
        )

    def outbound_in_flight(self, chain_id: ChainId) -> Call[Amount]:
        return self._view(
            "outboundInFlight(uint256)",
            chain_id,
            output_types=["uint256"],
            decoder=Amount,
        )

    def has_dispatcher(self, chain_id: ChainId) -> Call[bool]:
        return self._view("hasDispatcher(uint256)", chain_id, output_types=["bool"])

    def is_dispatcher_ready(self, chain_id: ChainId) -> Call[bool]:
        return self._view("isDispatcherReady(uint256)", chain_id, output_types=["bool"])

    def chain_blocked(self, chain_id: ChainId) -> Call[bool]:
        return self._view("chainBlocked(uint256)", chain_id, output_types=["bool"])

    def last_approved_observed_at(self, chain_id: ChainId) -> Call[Timestamp]:
        return self._view(
            "lastApprovedObservedAt(uint256)",
            chain_id,
            output_types=["uint64"],
            decoder=Timestamp,
        )

    def approve_balance(self, proposal_id: ProposalId) -> Call[None]:
        """``BALANCE_APPROVER`` only."""
        return self._write("approveBalance(uint256)", proposal_id)

    def claim_asset(self, amount: Amount) -> Call[None]:
        """Manager only (the vault); transfers ``min(amount, idle)`` to it."""
        return self._write("claimAsset(uint256)", amount)


class CrosschainDispatcher(ContractWrapper):
    """Read surface shared by both dispatcher transports."""

    def asset(self) -> Call[ChecksumAddress]:
        return self._view("ASSET()", output_types=["address"], decoder=_address)

    def asset_id(self) -> Call[AssetId]:
        return self._view(
            "ASSET_ID()", output_types=["bytes32"], decoder=lambda v: AssetId(bytes(v))
        )

    def factory(self) -> Call[ChecksumAddress]:
        return self._view("FACTORY()", output_types=["address"], decoder=_address)

    def executor_chain_id(self) -> Call[ChainId]:
        return self._view(
            "EXECUTOR_CHAIN_ID()", output_types=["uint256"], decoder=ChainId
        )

    def local_decimals(self) -> Call[Decimals]:
        return self._view("LOCAL_DECIMALS()", output_types=["uint8"], decoder=Decimals)

    def shared_decimals(self) -> Call[Decimals]:
        return self._view("SHARED_DECIMALS()", output_types=["uint8"], decoder=Decimals)

    def state_version(self) -> Call[int]:
        return self._view("stateVersion()", output_types=["uint64"])

    def tracked_idle(self) -> Call[Amount]:
        return self._view("trackedIdle()", output_types=["uint256"], decoder=Amount)

    def next_command_sequence(self) -> Call[int]:
        return self._view("nextCommandSequence()", output_types=["uint64"])

    def command_config_epoch(self) -> Call[int]:
        return self._view("commandConfigEpoch()", output_types=["uint64"])

    def is_allowed_vault(self, vault: ChecksumAddress) -> Call[bool]:
        return self._view("isAllowedVault(address)", vault, output_types=["bool"])

    def is_tracked_vault(self, vault: ChecksumAddress) -> Call[bool]:
        return self._view("isTrackedVault(address)", vault, output_types=["bool"])

    def command_status(self, command_id: CommandId) -> Call[CommandStatus]:
        return self._view(
            "commandStatus(bytes32)",
            command_id,
            output_types=["uint8"],
            decoder=CommandStatus,
        )


class CrosschainFactoryAbi(Enum):
    """ABI revision of the deployed factory's ``createExecutor``, for both
    transports. Factories are immutable, so the revisions coexist; pick the
    member matching the factory address:

    - ``LEGACY``: contracts release ``10f0f8e4``, no anchor band;
    - ``ANCHOR_BAND``: release ``6f107691``, the executor configuration ends
      with ``anchorBandBps``.

    Every other function of the factory is the same in both.
    """

    LEGACY = auto()
    ANCHOR_BAND = auto()


class CrosschainFactory(ContractWrapper):
    """Read surface shared by both factory transports."""

    def __init__(
        self, address: ChecksumAddress, abi: CrosschainFactoryAbi | None = None
    ):
        """``abi`` is read by ``create_executor`` only; see
        `CrosschainFactoryAbi`."""
        super().__init__(address)
        self._abi = abi

    def _executor_config(
        self,
        struct: str,
        values: tuple[object, ...],
        anchor_band_bps: int | None,
    ) -> tuple[str, tuple[object, ...]]:
        """The configuration struct of ``createExecutor`` and its values as the
        factory's ABI revision declares them."""
        abi = self._abi
        if abi is None:
            warnings.warn(
                f"{type(self).__name__}.create_executor without abi= selects "
                "CrosschainFactoryAbi.LEGACY, which newer factories reject; "
                "pass the member matching the factory address. A future major "
                "release requires abi=.",
                FutureWarning,
                stacklevel=3,
            )
            abi = CrosschainFactoryAbi.LEGACY
        if abi is CrosschainFactoryAbi.LEGACY:
            if anchor_band_bps is not None:
                raise ValueError(
                    "a CrosschainFactoryAbi.LEGACY factory takes no anchor_band_bps"
                )
            return struct, values
        if anchor_band_bps is None:
            raise ValueError("this factory ABI requires anchor_band_bps")
        return f"{struct[:-1]},uint256)", (*values, anchor_band_bps)

    def compute_executor_address(
        self, creator: ChecksumAddress, user_salt: bytes
    ) -> Call[ChecksumAddress]:
        """The CREATE3 address ``creator`` gets for ``user_salt``; independent of
        the executor bytecode, so a new version needs a new salt."""
        return self._view(
            "computeExecutorAddress(address,bytes32)",
            creator,
            user_salt,
            output_types=["address"],
            decoder=_address,
        )

    def executors_of(self, manager: PlasmaVaultAddress) -> Call[list[ChecksumAddress]]:
        """Every executor created with ``manager`` (a PlasmaVault) as its MANAGER."""
        return self._view(
            "executorsOf(address)",
            manager,
            output_types=["address[]"],
            decoder=_address_list,
        )

    def is_executor(self, executor: ChecksumAddress) -> Call[bool]:
        return self._view("isExecutor(address)", executor, output_types=["bool"])

    def salt_of(self, executor: ChecksumAddress) -> Call[bytes]:
        return self._view(
            "saltOf(address)", executor, output_types=["bytes32"], decoder=bytes
        )

    def creation_restricted(self) -> Call[bool]:
        return self._view("creationRestricted()", output_types=["bool"])

    def is_allowed_creator(self, creator: ChecksumAddress) -> Call[bool]:
        return self._view("isAllowedCreator(address)", creator, output_types=["bool"])

    def asset_frozen(self, asset_id: AssetId) -> Call[bool]:
        return self._view("assetFrozen(bytes32)", asset_id, output_types=["bool"])

    def creation_codes_configured(self) -> Call[bool]:
        return self._view("creationCodesConfigured()", output_types=["bool"])


def _earlier_observation(exc: Exception) -> Exception:
    """``observation()`` of a dispatcher that predates the 2026-10-21
    contracts release returns six fields where the released one returns
    eight; this SDK reads only the released layout."""
    return UnsupportedContractVersionError(
        "dispatcher observation() does not decode as the released 8-field "
        f"layout ({exc}): an earlier-generation dispatcher (pilot or canary "
        "lane) is not supported"
    )
