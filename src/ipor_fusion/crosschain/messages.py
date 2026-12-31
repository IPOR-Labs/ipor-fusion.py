"""Transport-agnostic crosschain wire vocabulary.

Mirrors ``contracts/crosschain/lib/CrosschainConstants.sol`` and
``CrosschainMessages.sol`` (the Stargate/LayerZero envelope) plus
``contracts/crosschain/ccip/lib/CcipMessages.sol`` (the CCIP envelope). Both
transports carry the same ``Command`` struct and the same per-action
``actionData`` tuples; only the envelope discriminators differ. Names follow
the Solidity sources.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import IntEnum

from eth_typing import ChecksumAddress
from eth_utils import to_checksum_address

from ipor_fusion.abi_encoding import encode
from ipor_fusion.core.address import _validate_not_zero_address
from ipor_fusion.core.contract import _abi_decode
from ipor_fusion.types import Amount, CommandId, PlasmaVaultAddress, Shares

#: ``CrosschainConstants.CODEC_VERSION`` -- the Stargate/LayerZero envelope
#: version of the newest contracts.
CODEC_VERSION = 5
#: ``CcipMessages.VERSION`` -- the CCIP envelope version of the newest contracts.
CCIP_VERSION = 4
# Contracts of the previous version stay deployed. Envelope, message types and
# ``Command`` are the same in both.
_CODEC_VERSIONS = (4, CODEC_VERSION)
_CCIP_VERSIONS = (3, CCIP_VERSION)


class BusinessAction(IntEnum):
    """``CrosschainConstants.BusinessAction``: the action inside a ``COMMAND``."""

    NONE = 0
    DEPOSIT = 1
    REDEEM = 2
    REQUEST_SHARES = 3
    REDEEM_FROM_REQUEST = 4


class MsgType(IntEnum):
    """``CrosschainConstants.MsgType``: the LayerZero envelope discriminator."""

    NONE = 0
    CREATE_DISPATCHER = 1
    DEPLOYMENT_ACK = 2
    DEPLOYMENT_NACK = 3
    UPDATE_VAULTS = 4
    OUTBOUND_TRANSFER = 5
    TRANSFER_SETTLED = 6
    RETURN_ASSETS_REQUEST = 7
    RETURN_STARTED = 8
    COMMAND = 9
    RETRY_COMMAND = 10
    CANCEL_COMMAND = 11
    ACK = 12
    NACK = 13
    RETURN_REJECTED = 14


class CcipMsgType(IntEnum):
    """``CcipMessages.CcipMsgType``: the CCIP envelope discriminator."""

    NONE = 0
    OUTBOUND_TRANSFER = 1
    TRANSFER_SETTLED = 2
    RETURN_REQUEST = 3
    RETURN_TRANSFER = 4
    COMMAND = 5
    COMMAND_ACK = 6
    COMMAND_NACK = 7
    UPDATE_VAULTS = 8
    CREATE_DISPATCHER = 9
    DEPLOYMENT_ACK = 10
    DEPLOYMENT_NACK = 11
    UPDATE_VAULTS_ACK = 12
    BALANCE_REQUEST = 13
    BALANCE_REPORT = 14
    RETURN_REJECTED = 15
    RETRY_COMMAND = 16
    CANCEL_COMMAND = 17


class CommandStatus(IntEnum):
    """``CrosschainConstants.CommandStatus``: dispatcher-side command lifecycle."""

    NONE = 0
    PENDING = 1
    SUCCEEDED = 2
    FAILED = 3
    CANCELLED = 4


class DeploymentStatus(IntEnum):
    """``CrosschainConstants.DeploymentStatus``: a dispatcher deployment request."""

    NONE = 0
    PENDING = 1
    DEPLOYED = 2
    FAILED = 3
    CANCELLED = 4
    REJECTED_OCCUPIED = 5


_ACTION_TYPES: dict[BusinessAction, list[str]] = {
    BusinessAction.DEPOSIT: ["address", "uint256", "uint256"],
    BusinessAction.REDEEM: ["address", "uint256", "uint256"],
    BusinessAction.REQUEST_SHARES: ["address", "address", "uint256", "uint256"],
    BusinessAction.REDEEM_FROM_REQUEST: [
        "address",
        "address",
        "uint256",
        "uint256",
        "address",
    ],
}
# Index of the target PlasmaVault inside each action tuple -- the command fuse
# validates that vault against the REMOTE_VAULT substrates of the destination.
_ACTION_VAULT_INDEX: dict[BusinessAction, int] = {
    BusinessAction.DEPOSIT: 0,
    BusinessAction.REDEEM: 0,
    BusinessAction.REQUEST_SHARES: 1,
    BusinessAction.REDEEM_FROM_REQUEST: 1,
}
# Index of the asset amount inside each action tuple: the DEPOSIT amount or the
# ``minAssets`` floor. Every other number in these tuples is a share amount.
_ACTION_ASSET_INDEX: dict[BusinessAction, int] = {
    BusinessAction.DEPOSIT: 1,
    BusinessAction.REDEEM: 2,
    BusinessAction.REDEEM_FROM_REQUEST: 3,
}

_ZERO_AMOUNT = Amount(0)
_ZERO_SHARES = Shares(0)

#: Solidity tuple type of ``Command`` as it appears inside fuse enter data.
COMMAND_TUPLE_TYPE = "(bytes32,uint64,uint64,uint8,uint64,bytes)"

#: ``CrosschainConstants.MAX_COMMAND_EXECUTION_GAS``: the largest
#: ``min_execution_gas`` a command may request.
MAX_COMMAND_EXECUTION_GAS = 14_000_000

#: ``type(uint256).max``: no ceiling on the REQUEST_SHARES fee.
NO_FEE_CEILING = Shares((1 << 256) - 1)


# The zero command id: no command, or one not yet assigned by the executor.
NO_COMMAND_ID = CommandId(bytes(32))


@dataclass(frozen=True, slots=True)
class Command:
    """``CrosschainMessages.Command``: one business command for a dispatcher.

    Build one with :meth:`deposit`, :meth:`redeem`, :meth:`request_shares` or
    :meth:`redeem_from_request` (the ``encode*Action`` helpers of the Solidity
    library). ``action_data`` goes to the command fuse as built, and the unit
    of its asset amounts (the DEPOSIT ``amount``, the ``min_assets`` of REDEEM
    and REDEEM_FROM_REQUEST) depends on the transport:

    - **Stargate:** *shared* decimals. The executor forwards them unchanged.
    - **CCIP:** the executor asset's *local* decimals. The executor divides by
      ``DECIMAL_CONVERSION_RATE`` (``10 ** (local - shared)``) and reverts
      ``AmountHasDust`` on a remainder; nothing is rounded.

    Share amounts are never converted on either. Where the rate is 1 (USDC, 6
    and 6) the two units coincide. Otherwise build a CCIP command with
    :meth:`deposit_ld`, :meth:`redeem_ld` or :meth:`redeem_from_request_ld`,
    which record that the amount is local: ``CcipLane.send_command`` refuses a
    non-zero amount that does not say so, and the Stargate command fuse refuses
    one that does. ``CcipCrosschainCommandFuse`` used directly does not know
    the rate and checks nothing. The record is not part of the wire data, so a
    decoded command does not carry it.

    The executor allocates ``command_id``, ``sequence`` and ``command_config_epoch``
    when it sends, so a fresh command leaves them zero; the CCIP retry and
    cancel operations address an existing command by its ``command_id``.

    ``min_execution_gas`` is the dispatcher-side gas the command needs (0 =
    the lane default). On CCIP it is a check only: above the budget the route
    delivers the executor reverts ``CommandBudgetAboveLane``, above
    :data:`MAX_COMMAND_EXECUTION_GAS` ``CommandBudgetAboveMax``; a retry or
    cancel ignores it. On Stargate a non-zero value on RETRY_COMMAND raises the
    stored command's budget.
    """

    action: BusinessAction
    action_data: bytes
    command_id: CommandId = NO_COMMAND_ID
    sequence: int = 0
    command_config_epoch: int = 0
    min_execution_gas: int = 0
    #: The asset amount was stated in local decimals (the ``*_ld`` builders).
    local_decimals: bool = False

    def __post_init__(self) -> None:
        if len(self.command_id) != 32:
            raise ValueError(f"command_id must be 32 bytes, got {len(self.command_id)}")
        if not 0 <= self.min_execution_gas <= MAX_COMMAND_EXECUTION_GAS:
            raise ValueError(
                f"min_execution_gas must be 0..{MAX_COMMAND_EXECUTION_GAS}, "
                f"got {self.min_execution_gas}"
            )

    def as_tuple(self) -> tuple[bytes, int, int, int, int, bytes]:
        """``(commandId, sequence, commandConfigEpoch, action,
        minExecutionGas, actionData)``."""
        return (
            self.command_id,
            self.sequence,
            self.command_config_epoch,
            int(self.action),
            self.min_execution_gas,
            self.action_data,
        )

    @classmethod
    def from_tuple(cls, values: tuple[bytes, int, int, int, int, bytes]) -> Command:
        command_id, sequence, config_epoch, action, min_gas, action_data = values
        return cls(
            action=BusinessAction(action),
            action_data=bytes(action_data),
            command_id=CommandId(bytes(command_id)),
            sequence=int(sequence),
            command_config_epoch=int(config_epoch),
            min_execution_gas=int(min_gas),
        )

    @property
    def target_vault(self) -> ChecksumAddress | None:
        """The remote vault this command acts on: any allowlisted ERC4626 for a
        deposit or redeem, a Plasma Vault for the async request path; ``None``
        for an action without a vault target."""
        index = _ACTION_VAULT_INDEX.get(self.action)
        if index is None:
            return None
        target = self.decode_action_data()[index]
        if not isinstance(target, str):
            raise TypeError(f"action vault decoded as {type(target).__name__}")
        return to_checksum_address(target)

    @property
    def asset_amount(self) -> int | None:
        """The asset amount inside ``action_data`` (DEPOSIT ``amount``,
        ``minAssets`` of the redeems); ``None`` for an action without one."""
        index = _ACTION_ASSET_INDEX.get(self.action)
        if index is None:
            return None
        amount = self.decode_action_data()[index]
        if not isinstance(amount, int):
            raise TypeError(f"action amount decoded as {type(amount).__name__}")
        return amount

    def decode_action_data(self) -> tuple[object, ...]:
        """The per-action tuple behind ``action_data``
        (``CrosschainMessages.decode*Action``), each value as ``eth_abi``
        decodes its ABI type: an ``int``, a lowercase hex ``str`` address or
        ``bytes``; the shape depends on the action."""
        types = _ACTION_TYPES.get(self.action)
        if types is None:
            raise ValueError(f"action {self.action.name} carries no action data")
        return _abi_decode(types, self.action_data)

    @classmethod
    def deposit(
        cls,
        vault: ChecksumAddress,
        amount_sd: Amount,
        min_shares: Shares = _ZERO_SHARES,
    ) -> Command:
        """``encodeDepositAction(vault, amount, minShares)``: the dispatcher
        deposits ``amount_sd`` of its tracked idle into ``vault`` (clamped to
        the idle it holds) and requires at least ``min_shares`` back.

        ``amount_sd`` is in shared decimals, the unit of a Stargate command. On
        CCIP use :meth:`deposit_ld` unless the decimal conversion rate is 1."""
        _validate_not_zero_address(vault, "vault")
        return cls(
            BusinessAction.DEPOSIT,
            _encode_action(BusinessAction.DEPOSIT, [vault, amount_sd, min_shares]),
        )

    @classmethod
    def deposit_ld(
        cls,
        vault: ChecksumAddress,
        amount_ld: Amount,
        min_shares: Shares = _ZERO_SHARES,
    ) -> Command:
        """:meth:`deposit` for CCIP: ``amount_ld`` is in the executor asset's
        local decimals and must be a multiple of the decimal conversion
        rate."""
        command = cls.deposit(vault, amount_ld, min_shares)
        return replace(command, local_decimals=True)

    @classmethod
    def redeem(
        cls,
        vault: ChecksumAddress,
        shares: Shares,
        min_assets: Amount = _ZERO_AMOUNT,
    ) -> Command:
        """``encodeRedeemAction(vault, shares, minAssets)``: the dispatcher
        redeems ``shares`` of ``vault`` into its tracked idle.

        ``min_assets`` is in shared decimals, the unit of a Stargate command.
        On CCIP use :meth:`redeem_ld` unless it is 0 or the rate is 1."""
        _validate_not_zero_address(vault, "vault")
        return cls(
            BusinessAction.REDEEM,
            _encode_action(BusinessAction.REDEEM, [vault, shares, min_assets]),
        )

    @classmethod
    def redeem_ld(
        cls,
        vault: ChecksumAddress,
        shares: Shares,
        min_assets_ld: Amount,
    ) -> Command:
        """:meth:`redeem` for CCIP: ``min_assets_ld`` is in the executor
        asset's local decimals and must be a multiple of the decimal conversion
        rate."""
        command = cls.redeem(vault, shares, min_assets_ld)
        return replace(command, local_decimals=True)

    @classmethod
    def request_shares(
        cls,
        withdraw_manager: ChecksumAddress,
        plasma_vault: PlasmaVaultAddress,
        shares: Shares,
        max_fee_shares: Shares,
    ) -> Command:
        """``encodeRequestSharesAction(withdrawManager, plasmaVault, shares,
        maxFeeShares)``: enter the remote PlasmaVault's scheduled-withdrawal
        queue. ``max_fee_shares`` caps the request fee in share units
        (:data:`NO_FEE_CEILING` for none); above it the dispatcher reverts
        ``RequestSharesFeeExceeded``. Shares are never rescaled by decimals."""
        _validate_not_zero_address(withdraw_manager, "withdraw_manager")
        _validate_not_zero_address(plasma_vault, "plasma_vault")
        return cls(
            BusinessAction.REQUEST_SHARES,
            _encode_action(
                BusinessAction.REQUEST_SHARES,
                [withdraw_manager, plasma_vault, shares, max_fee_shares],
            ),
        )

    @classmethod
    def redeem_from_request(
        cls,
        withdraw_manager: ChecksumAddress,
        plasma_vault: PlasmaVaultAddress,
        shares: Shares,
        min_assets: Amount,
        receiver: ChecksumAddress,
    ) -> Command:
        """``encodeRedeemFromRequestAction(...)``: claim a released scheduled
        withdrawal.

        ``min_assets`` is in shared decimals, the unit of a Stargate command.
        On CCIP use :meth:`redeem_from_request_ld` unless it is 0 or the rate
        is 1."""
        _validate_not_zero_address(withdraw_manager, "withdraw_manager")
        _validate_not_zero_address(plasma_vault, "plasma_vault")
        _validate_not_zero_address(receiver, "receiver")
        return cls(
            BusinessAction.REDEEM_FROM_REQUEST,
            _encode_action(
                BusinessAction.REDEEM_FROM_REQUEST,
                [withdraw_manager, plasma_vault, shares, min_assets, receiver],
            ),
        )

    @classmethod
    def redeem_from_request_ld(
        cls,
        withdraw_manager: ChecksumAddress,
        plasma_vault: PlasmaVaultAddress,
        shares: Shares,
        min_assets_ld: Amount,
        receiver: ChecksumAddress,
    ) -> Command:
        """:meth:`redeem_from_request` for CCIP: ``min_assets_ld`` is in the
        executor asset's local decimals and must be a multiple of the decimal
        conversion rate."""
        command = cls.redeem_from_request(
            withdraw_manager, plasma_vault, shares, min_assets_ld, receiver
        )
        return replace(command, local_decimals=True)


#: The all-zero command the command fuses expect on operations that carry none.
EMPTY_COMMAND = Command(BusinessAction.NONE, b"")


def _encode_action(action: BusinessAction, values: Sequence[object]) -> bytes:
    return encode(_ACTION_TYPES[action], values)


def _unwrap(
    raw: bytes, versions: tuple[int, ...], codec: str
) -> tuple[int, int, bytes]:
    version, msg_type, data = _abi_decode(["uint8", "uint8", "bytes"], raw)
    if version not in versions:
        raise ValueError(f"unsupported {codec} version {version}")
    return version, msg_type, bytes(data)


def decode_envelope(raw: bytes) -> tuple[MsgType, bytes]:
    """``CrosschainMessages.decodeEnvelope``: unwrap
    ``abi.encode(uint8 codecVersion, uint8 msgType, bytes data)`` of codec
    version 4 or 5. The ``UpdateVaults`` struct in ``UPDATE_VAULTS`` data gained
    ``SweepFloor[] floors`` in version 5; read :func:`envelope_version` before
    decoding it."""
    _, msg_type, data = _unwrap(raw, _CODEC_VERSIONS, "codec")
    if msg_type == MsgType.NONE or msg_type > max(MsgType):
        raise ValueError(f"unsupported message type {msg_type}")
    return MsgType(msg_type), data


def envelope_version(raw: bytes) -> int:
    """The codec version of a Stargate/LayerZero envelope; ``ValueError`` for a
    version :func:`decode_envelope` does not read."""
    return _unwrap(raw, _CODEC_VERSIONS, "codec")[0]


def decode_ccip_envelope(raw: bytes) -> tuple[CcipMsgType, bytes]:
    """``CcipMessages.decode``: unwrap
    ``abi.encode(uint8 version, uint8 messageType, bytes data)`` of version 3 or
    4. Version 4 changed the payload behind the envelope, so read
    :func:`ccip_envelope_version` before decoding it: the ``extra`` of
    ``UPDATE_VAULTS`` went from ``(address[] vaults, bool allowed,
    bool replace)`` to the same plus ``(address vault, uint256 minAssets)[]
    floors``, and ``DEPLOYMENT_NACK`` data gained a fifth word, ``expiresAt``."""
    _, msg_type, data = _unwrap(raw, _CCIP_VERSIONS, "CCIP codec")
    if msg_type == CcipMsgType.NONE or msg_type > max(CcipMsgType):
        raise ValueError(f"unsupported CCIP message type {msg_type}")
    return CcipMsgType(msg_type), data


def ccip_envelope_version(raw: bytes) -> int:
    """The version of a CCIP envelope; ``ValueError`` for a version
    :func:`decode_ccip_envelope` does not read."""
    return _unwrap(raw, _CCIP_VERSIONS, "CCIP codec")[0]


def decode_command(data: bytes) -> Command:
    """``CrosschainMessages.decodeCommand``: the ``Command`` behind a
    ``COMMAND`` envelope's inner data."""
    (values,) = _abi_decode([COMMAND_TUPLE_TYPE], data)
    return Command.from_tuple(values)


class TrackedVaultPricing(IntEnum):
    """``TrackedVaultPricingLib`` outcome of one tracked vault in a dispatcher
    observation: priced, or why its value is left out of the accounted
    balance."""

    PRICED = 0
    BALANCE_OF_FAILED = 1
    CONVERT_TO_ASSETS_FAILED = 2
    ASSET_DRIFT = 3


class CrosschainTransportKind(IntEnum):
    """``CrosschainTransportTypes.CrosschainTransportKind``. Only the CCIP
    executor reports it on-chain (``transportKind()``); a Stargate executor is
    recognized by its ``STARGATE_POOL()`` immutable instead."""

    UNDEFINED = 0
    STARGATE_LAYERZERO = 1
    CHAINLINK_CCIP = 2
