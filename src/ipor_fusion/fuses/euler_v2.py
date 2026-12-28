"""Euler V2 fuses: collateral supply and EulerSwap v2 LP-pool deploy/decommission.

Mirrors the Solidity `EulerV2SupplyFuse` and `EulerV2SwapDeployFuse`
(`ipor-fusion/contracts/fuses/euler/`). The deploy fuse's `enter` is a CREATE2
pool deployment: the caller must pass a `predicted_pool` equal to
`factory.computePoolAddress(static_params, salt)` whose low 14 address bits
satisfy the Uniswap-v4 hook-flag constraint (salt mined off-chain).

The module also holds the market-11 substrate codec: `EulerV2Substrate` with
its encoder `euler_substrate`, `EulerV2SwapPoolSubstrate` with its encoder
`euler_swap_pool_substrate`, and `decode_euler_v2_substrate`, which decodes a
word of either kind.
"""

from __future__ import annotations

from dataclasses import dataclass

from eth_typing import ChecksumAddress
from eth_utils import to_checksum_address

from ipor_fusion.fuses.base import Fuse, FuseAction, _validate_not_zero_address
from ipor_fusion.types import Amount, EulerSubAccountId, parse_checksum_address


def _substrate_word(substrate: bytes) -> int:
    if len(substrate) != 32:
        raise ValueError(f"an Euler V2 substrate is 32 bytes, got {len(substrate)}")
    return int.from_bytes(substrate, "big")


def _is_swap_pool_word(word: int) -> bool:
    # EulerFuseLib.isSwapPoolSubstrate: bit 64 alone decides; the contracts
    # ignore the flag bytes, the other kind bits and the padding.
    return word >> 64 & 0x01 == 1


def _sub_account_address(
    plasma_vault: ChecksumAddress, sub_account_id: EulerSubAccountId
) -> ChecksumAddress:
    vault = int(parse_checksum_address(plasma_vault), 16)
    return to_checksum_address(f"0x{vault ^ sub_account_id:040x}")


@dataclass(frozen=True, slots=True)
class EulerV2Substrate:
    """A decoded Euler V2 market substrate (`EulerFuseLib.EulerSubstrate`).

    Its bytes32 form is `EulerFuseLib.substrateToBytes32`:
    `eulerVault<<96 | isCollateral<<88 | canBorrow<<80 | subAccounts<<72`,
    with bits 0-71 zero. A word with bit 64 set is a pool entry
    (`EulerV2SwapPoolSubstrate`).

    Raises ``ValueError`` unless ``euler_vault`` is an address
    `parse_checksum_address` accepts, both flags are ``bool`` and
    ``sub_account_id`` fits in a byte.
    """

    euler_vault: ChecksumAddress
    is_collateral: bool
    can_borrow: bool
    sub_account_id: EulerSubAccountId

    def __post_init__(self) -> None:
        _validate_sub_account(self.sub_account_id, "sub_account_id")
        _validate_flag(self.is_collateral, "is_collateral")
        _validate_flag(self.can_borrow, "can_borrow")
        # Checksummed once here, so equal addresses give equal instances.
        object.__setattr__(
            self, "euler_vault", parse_checksum_address(self.euler_vault)
        )

    @classmethod
    def from_bytes(cls, substrate: bytes) -> EulerV2Substrate:
        """Inverse of `EulerFuseLib.substrateToBytes32` (layout in the class
        docstring).

        Raises ``ValueError`` unless ``substrate`` is 32 bytes with bit 64
        clear."""
        word = _substrate_word(substrate)
        if _is_swap_pool_word(word):
            raise ValueError(
                "an EulerSwap pool entry, not an Euler vault entry; decode "
                "either kind with decode_euler_v2_substrate"
            )
        return cls(
            euler_vault=to_checksum_address(f"0x{word >> 96:040x}"),
            is_collateral=bool(word >> 88 & 0x01),
            can_borrow=bool(word >> 80 & 0x01),
            sub_account_id=EulerSubAccountId(word >> 72 & 0xFF),
        )

    def to_bytes(self) -> bytes:
        """`EulerFuseLib.substrateToBytes32`: the canonical 32-byte word (layout
        in the class docstring)."""
        word = (
            (int(self.euler_vault, 16) << 96)
            | ((1 if self.is_collateral else 0) << 88)
            | ((1 if self.can_borrow else 0) << 80)
            | (self.sub_account_id << 72)
        )
        return word.to_bytes(32, "big")

    def sub_account(self, plasma_vault: ChecksumAddress) -> ChecksumAddress:
        """`EulerFuseLib.generateSubAccountAddress`: the vault address XOR the id.

        Raises ``ValueError`` unless `parse_checksum_address` accepts
        ``plasma_vault``."""
        return _sub_account_address(plasma_vault, self.sub_account_id)


@dataclass(frozen=True, slots=True)
class EulerV2SwapPoolSubstrate:
    """A decoded EulerSwap pool entry of the Euler V2 market.

    Its bytes32 form is `EulerFuseLib.swapPoolSubstrateToBytes32`:
    `pool<<96 | subAccount<<72 | 1<<64`. Decoding reads only bit 64, as
    `EulerFuseLib.isSwapPoolSubstrate` does, and ignores the flag bytes and
    the padding. A pool entry grants nothing but the pool's valuation: the
    market's balance fuse values the pool through its `getAssets()`.

    Raises ``ValueError`` unless ``pool`` is an address
    `parse_checksum_address` accepts and ``sub_account_id`` fits in a byte.
    """

    pool: ChecksumAddress
    sub_account_id: EulerSubAccountId

    def __post_init__(self) -> None:
        _validate_sub_account(self.sub_account_id, "sub_account_id")
        # Checksummed once here, so equal addresses give equal instances.
        object.__setattr__(self, "pool", parse_checksum_address(self.pool))

    @classmethod
    def from_bytes(cls, substrate: bytes) -> EulerV2SwapPoolSubstrate:
        """Inverse of `EulerFuseLib.swapPoolSubstrateToBytes32` (layout in the
        class docstring).

        Raises ``ValueError`` unless ``substrate`` is 32 bytes with bit 64 set."""
        word = _substrate_word(substrate)
        if not _is_swap_pool_word(word):
            raise ValueError(
                "an Euler vault entry, not a pool entry; decode either kind "
                "with decode_euler_v2_substrate"
            )
        return cls(
            pool=to_checksum_address(f"0x{word >> 96:040x}"),
            sub_account_id=EulerSubAccountId(word >> 72 & 0xFF),
        )

    def to_bytes(self) -> bytes:
        """`EulerFuseLib.swapPoolSubstrateToBytes32`: the canonical 32-byte word
        (layout in the class docstring)."""
        word = (int(self.pool, 16) << 96) | (self.sub_account_id << 72) | (1 << 64)
        return word.to_bytes(32, "big")

    def sub_account(self, plasma_vault: ChecksumAddress) -> ChecksumAddress:
        """The EVC account that owns the pool
        (`EulerFuseLib.generateSubAccountAddress`: the vault address XOR the id).

        Raises ``ValueError`` unless `parse_checksum_address` accepts
        ``plasma_vault``."""
        return _sub_account_address(plasma_vault, self.sub_account_id)


def decode_euler_v2_substrate(
    substrate: bytes,
) -> EulerV2Substrate | EulerV2SwapPoolSubstrate:
    """Decode a market-11 substrate of either kind, by its bit 64.

    The union may grow if the contracts add a kind: match each type
    explicitly and treat anything else as unknown. Raises ``ValueError``
    unless ``substrate`` is 32 bytes.
    """
    if _is_swap_pool_word(_substrate_word(substrate)):
        return EulerV2SwapPoolSubstrate.from_bytes(substrate)
    return EulerV2Substrate.from_bytes(substrate)


def euler_substrate(
    *,
    euler_vault: ChecksumAddress,
    is_collateral: bool,
    can_borrow: bool,
    sub_account: int,
) -> bytes:
    """Pack an Euler `EulerSubstrate` into its bytes32 market-substrate form.

    The layout is `EulerFuseLib.substrateToBytes32`, as `EulerV2Substrate`
    describes it. Raises ``ValueError`` on an ``euler_vault`` that
    `parse_checksum_address` refuses, a flag that is not a ``bool`` or a
    ``sub_account`` outside 0-255.
    """
    # Checked here too, so the error names this function's argument.
    _validate_sub_account(sub_account)
    return EulerV2Substrate(
        euler_vault=euler_vault,
        is_collateral=is_collateral,
        can_borrow=can_borrow,
        sub_account_id=EulerSubAccountId(sub_account),
    ).to_bytes()


def euler_swap_pool_substrate(*, pool: ChecksumAddress, sub_account: int) -> bytes:
    """Pack an EulerSwap pool entry into its bytes32 market-substrate form.

    The layout is `EulerFuseLib.swapPoolSubstrateToBytes32`, as
    `EulerV2SwapPoolSubstrate` describes it. `EulerV2SwapDeployFuse.enter`
    reverts unless market 11 grants this entry for the predicted pool and its
    sub-account. Raises ``ValueError`` on a zero ``pool``, one that
    `parse_checksum_address` refuses, or a ``sub_account`` outside 0-255.
    """
    # Checked here too, so the error names this function's argument.
    _validate_sub_account(sub_account)
    _validate_not_zero_address(pool, "pool")
    return EulerV2SwapPoolSubstrate(
        pool=pool, sub_account_id=EulerSubAccountId(sub_account)
    ).to_bytes()


def _validate_flag(flag: bool, name: str) -> None:
    # Packed by truth value otherwise, so "no" would grant the permission.
    if not isinstance(flag, bool):
        raise ValueError(f"{name} must be a bool, got {flag!r}")


def _validate_sub_account(sub_account: int, name: str = "sub_account") -> None:
    # `True` would name sub-account 1.
    if isinstance(sub_account, bool) or not isinstance(sub_account, int):
        raise ValueError(f"{name} must be an integer, got {sub_account!r}")
    if not 0 <= sub_account <= 0xFF:
        raise ValueError(f"{name} must be a single byte (0-255), got {sub_account}")


def _sub_account_byte(sub_account: int) -> bytes:
    _validate_sub_account(sub_account)
    return bytes([sub_account])


@dataclass(frozen=True, slots=True)
class EulerSwapStaticParams:
    """Immutable EulerSwap pool configuration (vaults, owner account, fees)."""

    supply_vault0: ChecksumAddress
    supply_vault1: ChecksumAddress
    borrow_vault0: ChecksumAddress
    borrow_vault1: ChecksumAddress
    euler_account: ChecksumAddress
    fee_recipient: ChecksumAddress

    def as_tuple(
        self,
    ) -> tuple[
        ChecksumAddress,
        ChecksumAddress,
        ChecksumAddress,
        ChecksumAddress,
        ChecksumAddress,
        ChecksumAddress,
    ]:
        """The ``StaticParams`` struct in field order, as ``eth_abi`` encodes it."""
        return (
            self.supply_vault0,
            self.supply_vault1,
            self.borrow_vault0,
            self.borrow_vault1,
            self.euler_account,
            self.fee_recipient,
        )


@dataclass(frozen=True, slots=True)
class EulerSwapDynamicParams:
    """Mutable curve / fee configuration applied on pool activation."""

    equilibrium_reserve0: int
    equilibrium_reserve1: int
    min_reserve0: int
    min_reserve1: int
    price_x: int
    price_y: int
    concentration_x: int
    concentration_y: int
    fee0: int
    fee1: int
    expiration: int
    swap_hooked_operations: int
    swap_hook: ChecksumAddress

    def as_tuple(
        self,
    ) -> tuple[
        int, int, int, int, int, int, int, int, int, int, int, int, ChecksumAddress
    ]:
        """The ``DynamicParams`` struct in field order, as ``eth_abi`` encodes it."""
        return (
            self.equilibrium_reserve0,
            self.equilibrium_reserve1,
            self.min_reserve0,
            self.min_reserve1,
            self.price_x,
            self.price_y,
            self.concentration_x,
            self.concentration_y,
            self.fee0,
            self.fee1,
            self.expiration,
            self.swap_hooked_operations,
            self.swap_hook,
        )


@dataclass(frozen=True, slots=True)
class EulerSwapInitialState:
    """Initial virtual reserves used when the pool curve is activated."""

    reserve0: int
    reserve1: int

    def as_tuple(self) -> tuple[int, int]:
        """The ``InitialState`` struct in field order, as ``eth_abi`` encodes it."""
        return (self.reserve0, self.reserve1)


class EulerV2SupplyFuse(Fuse):
    """Fuse for supplying/withdrawing collateral on an Euler V2 vault sub-account."""

    SIGNATURES = (
        "enter((address,uint256,bytes1))",
        "exit((address,uint256,bytes1))",
    )

    def supply(
        self,
        *,
        euler_vault: ChecksumAddress,
        max_amount: Amount,
        sub_account: int,
    ) -> FuseAction:
        self._validate_address(euler_vault, "euler_vault")
        return self._action_raw(
            "enter((address,uint256,bytes1))",
            [[euler_vault, max_amount, _sub_account_byte(sub_account)]],
        )

    def withdraw(
        self,
        *,
        euler_vault: ChecksumAddress,
        max_amount: Amount,
        sub_account: int,
    ) -> FuseAction:
        self._validate_address(euler_vault, "euler_vault")
        return self._action_raw(
            "exit((address,uint256,bytes1))",
            [[euler_vault, max_amount, _sub_account_byte(sub_account)]],
        )


class EulerV2CollateralFuse(Fuse):
    """Fuse for enabling/disabling an Euler V2 vault as EVC collateral for a sub-account."""

    SIGNATURES = (
        "enter((address,bytes1))",
        "exit((address,bytes1))",
    )

    def enable_collateral(
        self, *, euler_vault: ChecksumAddress, sub_account: int
    ) -> FuseAction:
        self._validate_address(euler_vault, "euler_vault")
        return self._action_raw(
            "enter((address,bytes1))",
            [[euler_vault, _sub_account_byte(sub_account)]],
        )

    def disable_collateral(
        self, *, euler_vault: ChecksumAddress, sub_account: int
    ) -> FuseAction:
        self._validate_address(euler_vault, "euler_vault")
        return self._action_raw(
            "exit((address,bytes1))",
            [[euler_vault, _sub_account_byte(sub_account)]],
        )


class EulerV2ControllerFuse(Fuse):
    """Fuse for enabling/disabling an Euler V2 vault as the EVC controller for a sub-account."""

    SIGNATURES = (
        "enter((address,bytes1))",
        "exit((address,bytes1))",
    )

    def enable_controller(
        self, *, euler_vault: ChecksumAddress, sub_account: int
    ) -> FuseAction:
        self._validate_address(euler_vault, "euler_vault")
        return self._action_raw(
            "enter((address,bytes1))",
            [[euler_vault, _sub_account_byte(sub_account)]],
        )

    def disable_controller(
        self, *, euler_vault: ChecksumAddress, sub_account: int
    ) -> FuseAction:
        self._validate_address(euler_vault, "euler_vault")
        return self._action_raw(
            "exit((address,bytes1))",
            [[euler_vault, _sub_account_byte(sub_account)]],
        )


class EulerV2BorrowFuse(Fuse):
    """Fuse for borrowing/repaying an Euler V2 vault's underlying asset on a sub-account."""

    SIGNATURES = (
        "enter((address,uint256,bytes1))",
        "exit((address,uint256,bytes1))",
    )

    def borrow(
        self,
        *,
        euler_vault: ChecksumAddress,
        asset_amount: Amount,
        sub_account: int,
    ) -> FuseAction:
        self._validate_address(euler_vault, "euler_vault")
        return self._action_raw(
            "enter((address,uint256,bytes1))",
            [[euler_vault, asset_amount, _sub_account_byte(sub_account)]],
        )

    def repay(
        self,
        *,
        euler_vault: ChecksumAddress,
        max_asset_amount: Amount,
        sub_account: int,
    ) -> FuseAction:
        self._validate_address(euler_vault, "euler_vault")
        return self._action_raw(
            "exit((address,uint256,bytes1))",
            [[euler_vault, max_asset_amount, _sub_account_byte(sub_account)]],
        )


class EulerV2SwapDeployFuse(Fuse):
    """Fuse for deploying and decommissioning an EulerSwap v2 LP pool.

    `deploy` installs the (CREATE2-predicted) pool as the EVC account operator
    and deploys it via the factory; `decommission` removes that authorization.

    Before `deploy`, a vault needs:

    - The pool entry granted on market 11 for the deploy's pool and
      sub-account. `euler_swap_pool_substrate` builds it. Without it, `enter`
      reverts with `EulerV2SwapDeployFusePoolNotGranted`. Every later grant of
      the market must keep the entry and the pool's supply, collateral and
      borrow eVault entries, since a grant replaces the whole list: the
      balance fuse values a pool only on a sub-account that keeps an eVault
      entry, while the pool keeps borrowing whatever the grant says. The SDK
      reads the assets and borrow vaults of every granted pool from the pool
      itself.
    - On sub-account 0, no supply vault whose address is the Plasma Vault's
      `asset()`. Otherwise `enter` reverts with
      `EulerV2SwapDeployFuseSubAccountZeroUsesVaultAsset`. A supply vault whose
      asset is the same token is fine.
    - The market-11 balance fuse and every Euler action fuse built from the
      contracts of 2026-11-19 or later. Fuses built from earlier contracts read
      a pool entry as an Euler vault.
    """

    SIGNATURES = (
        "enter(((address,address,address,address,address,address),(uint112,uint112,uint112,uint112,uint80,uint80,uint64,uint64,uint64,uint64,uint40,uint8,address),(uint112,uint112),bytes32,address,bytes1))",
        "exit((address,bytes1))",
    )

    _ENTER_SIGNATURE = (
        "enter("
        "((address,address,address,address,address,address),"
        "(uint112,uint112,uint112,uint112,uint80,uint80,uint64,uint64,"
        "uint64,uint64,uint40,uint8,address),"
        "(uint112,uint112),bytes32,address,bytes1))"
    )
    _EXIT_SIGNATURE = "exit((address,bytes1))"

    def deploy(
        self,
        *,
        static_params: EulerSwapStaticParams,
        dynamic_params: EulerSwapDynamicParams,
        initial_state: EulerSwapInitialState,
        salt: bytes,
        predicted_pool: ChecksumAddress,
        sub_account: int,
    ) -> FuseAction:
        self._validate_address(predicted_pool, "predicted_pool")
        self._validate_address(
            static_params.euler_account, "static_params.euler_account"
        )
        if len(salt) != 32:
            raise ValueError(f"salt must be 32 bytes, got {len(salt)}")
        return self._action_raw(
            self._ENTER_SIGNATURE,
            [
                [
                    static_params.as_tuple(),
                    dynamic_params.as_tuple(),
                    initial_state.as_tuple(),
                    salt,
                    predicted_pool,
                    _sub_account_byte(sub_account),
                ]
            ],
        )

    def decommission(
        self,
        *,
        pool: ChecksumAddress,
        sub_account: int,
    ) -> FuseAction:
        self._validate_address(pool, "pool")
        return self._action_raw(
            self._EXIT_SIGNATURE,
            [[pool, _sub_account_byte(sub_account)]],
        )


class EulerV2SwapReconfigureFuse(Fuse):
    """Fuse for updating the mutable curve / fee parameters of an EulerSwap pool.

    Reconfiguration is one-directional: there is no `exit` (decommissioning is
    handled by `EulerV2SwapDeployFuse.decommission`).
    """

    SIGNATURES = (
        "enter((address,bytes1,(uint112,uint112,uint112,uint112,uint80,uint80,uint64,uint64,uint64,uint64,uint40,uint8,address),(uint112,uint112)))",
    )

    _ENTER_SIGNATURE = (
        "enter("
        "(address,bytes1,"
        "(uint112,uint112,uint112,uint112,uint80,uint80,uint64,uint64,"
        "uint64,uint64,uint40,uint8,address),"
        "(uint112,uint112)))"
    )

    def reconfigure(
        self,
        *,
        pool: ChecksumAddress,
        sub_account: int,
        dynamic_params: EulerSwapDynamicParams,
        initial_state: EulerSwapInitialState,
    ) -> FuseAction:
        self._validate_address(pool, "pool")
        return self._action_raw(
            self._ENTER_SIGNATURE,
            [
                [
                    pool,
                    _sub_account_byte(sub_account),
                    dynamic_params.as_tuple(),
                    initial_state.as_tuple(),
                ]
            ],
        )


@dataclass(frozen=True, slots=True)
class EulerV2BatchItem:
    """A single EVC batch operation: a raw call to `target_contract` executed on
    behalf of the vault sub-account `on_behalf_of_account`.

    `data` is the ABI-encoded calldata of the inner op (e.g. `EVC.enableController`,
    `eVault.borrow`, `eVault.repay`, `eVault.disableController`).
    """

    target_contract: ChecksumAddress
    on_behalf_of_account: int
    data: bytes

    def as_tuple(self) -> tuple[ChecksumAddress, bytes, bytes]:
        """The EVC ``BatchItem`` as the fuse encodes it: target, the one-byte
        sub-account id, calldata."""
        return (
            self.target_contract,
            _sub_account_byte(self.on_behalf_of_account),
            self.data,
        )


class EulerV2BatchFuse(Fuse):
    """Fuse executing a batch of Euler V2 operations atomically via `EVC.batch`.

    Supported inner operations: deposit, withdraw, borrow, repay, repayWithShares,
    enableController, disableController. `assets_for_approvals` /
    `euler_vaults_for_approvals` are set to max-approval before the batch and reset
    to zero after (e.g. to let an eVault pull the asset on deposit/repay).
    """

    SIGNATURES = ("enter(((address,bytes1,bytes)[],address[],address[]))",)

    _ENTER_SIGNATURE = "enter(((address,bytes1,bytes)[],address[],address[]))"

    def batch(
        self,
        *,
        items: list[EulerV2BatchItem],
        assets_for_approvals: list[ChecksumAddress] | None = None,
        euler_vaults_for_approvals: list[ChecksumAddress] | None = None,
    ) -> FuseAction:
        self._validate_non_empty_list(items, "items")
        assets = list(assets_for_approvals or [])
        vaults = list(euler_vaults_for_approvals or [])
        if len(assets) != len(vaults):
            raise ValueError(
                "assets_for_approvals and euler_vaults_for_approvals must have the "
                f"same length, got {len(assets)} and {len(vaults)}"
            )
        return self._action_raw(
            self._ENTER_SIGNATURE,
            [[[item.as_tuple() for item in items], assets, vaults]],
        )


class EulerV2SwapRegistryFuse(Fuse):
    """Fuse for registering / unregistering an EulerSwap v2 pool in the public registry.

    Registration is always zero-bond (the PlasmaVault cannot source native ETH).
    `unregister` requires the pool's EVC account operator to have been removed
    first (via `EulerV2SwapDeployFuse.decommission`), otherwise the live registry
    reverts `OldOperatorStillInstalled`.
    """

    SIGNATURES = (
        "enter((address,bytes1))",
        "exit((address,bytes1))",
    )

    _ENTER_SIGNATURE = "enter((address,bytes1))"
    _EXIT_SIGNATURE = "exit((address,bytes1))"

    def register(
        self,
        *,
        pool: ChecksumAddress,
        sub_account: int,
    ) -> FuseAction:
        self._validate_address(pool, "pool")
        return self._action_raw(
            self._ENTER_SIGNATURE,
            [[pool, _sub_account_byte(sub_account)]],
        )

    def unregister(
        self,
        *,
        pool: ChecksumAddress,
        sub_account: int,
    ) -> FuseAction:
        self._validate_address(pool, "pool")
        return self._action_raw(
            self._EXIT_SIGNATURE,
            [[pool, _sub_account_byte(sub_account)]],
        )
