import warnings
from enum import Enum, auto

from eth_typing import ChecksumAddress

from ipor_fusion.fuses.base import Fuse, FuseAction
from ipor_fusion.types import Amount, FuseAddress, Shares


class ERC4626SupplyFuseAbi(Enum):
    """ABI revision of the deployed Erc4626SupplyFuse contract.

    Deployed fuses are immutable, so the revisions coexist, sometimes on one
    chain. Pick the member matching the fuse address this instance is bound to;
    the fields of the deployed ``exit`` struct tell them apart:

    - ``LEGACY``: ``exit(vault, amount)``, no slippage bounds;
    - ``MIN_SHARES_OUT``: ``exit(vault, amount, maxSharesBurned)``, and
      ``enter`` takes ``minSharesOut``;
    - ``MIN_ASSETS_OUT``: ``exit(vault, amount, maxSharesBurned,
      minAssetsOut)``, and ``enter`` takes ``minSharesOut``.
    """

    LEGACY = auto()
    MIN_SHARES_OUT = auto()
    MIN_ASSETS_OUT = auto()


_SUPPLY_SIGNATURES = (
    "enter((address,uint256))",
    "enter((address,uint256,uint256))",
    "exit((address,uint256))",
    "exit((address,uint256,uint256))",
    "exit((address,uint256,uint256,uint256))",
)


class _Erc4626SupplyFuse(Fuse):
    """The encoder of the Erc4626SupplyFuse contract, deployed for generic
    ERC-4626 vaults, Gearbox V3 pools and Fluid vaults. Each has its own class,
    none a subclass of another, which declares ``_SUPPLY_SIGNATURES``."""

    def __init__(
        self,
        address: FuseAddress,
        abi: ERC4626SupplyFuseAbi | None = None,
    ):
        """``abi`` must match the deployed fuse at ``address`` (see
        `ERC4626SupplyFuseAbi`). Omitting it is deprecated: it warns and selects
        ``LEGACY``, which the newer fuses reject."""
        super().__init__(address)
        if abi is None:
            warnings.warn(
                f"{type(self).__name__} without abi= selects "
                "ERC4626SupplyFuseAbi.LEGACY; pass the member matching the "
                "deployed fuse (LEGACY, MIN_SHARES_OUT or MIN_ASSETS_OUT). A "
                "future major release requires abi=.",
                # Shown by default, unlike DeprecationWarning: most callers
                # are scripts and keepers with no test run to surface it.
                FutureWarning,
                stacklevel=2,
            )
            abi = ERC4626SupplyFuseAbi.LEGACY
        self._abi = abi

    def supply(
        self,
        *,
        vault_address: ChecksumAddress,
        amount: Amount,
        min_shares_out: Shares | None = None,
    ) -> FuseAction:
        """Deposit up to ``amount`` of the vault's asset; the fuse caps it at the
        Plasma Vault's balance and does nothing when that is zero. A deposit
        that mints fewer than ``min_shares_out`` shares reverts (every revision but
        LEGACY, where it is required; 0 means no minimum)."""
        self._validate_address(vault_address, "vault_address")
        self._validate_amount(amount, "amount")
        if not self._takes_bound(
            "min_shares_out", min_shares_out, since=ERC4626SupplyFuseAbi.MIN_SHARES_OUT
        ):
            return self._action_raw(
                "enter((address,uint256))", [[vault_address, amount]]
            )
        return self._action_raw(
            "enter((address,uint256,uint256))",
            [[vault_address, amount, min_shares_out]],
        )

    def withdraw(
        self,
        *,
        vault_address: ChecksumAddress,
        amount: Amount,
        max_shares_burned: Shares | None = None,
        min_assets_out: Amount | None = None,
    ) -> FuseAction:
        """Withdraw up to ``amount`` of the vault's asset. The action reverts when
        it burns more than ``max_shares_burned`` shares (every revision but
        LEGACY, where it is required; 0 means no limit), or when a full exit pays
        less than ``min_assets_out`` (MIN_ASSETS_OUT only, where it is required;
        0 means no minimum). With nothing to withdraw the action does nothing,
        whatever the bounds. A full exit is an ``amount`` that reaches what the
        Plasma Vault can withdraw; a smaller one pays exactly ``amount``, and the
        fuse does not check ``min_assets_out``."""
        self._validate_address(vault_address, "vault_address")
        self._validate_amount(amount, "amount")
        limits_shares = self._takes_bound(
            "max_shares_burned",
            max_shares_burned,
            since=ERC4626SupplyFuseAbi.MIN_SHARES_OUT,
        )
        limits_assets = self._takes_bound(
            "min_assets_out", min_assets_out, since=ERC4626SupplyFuseAbi.MIN_ASSETS_OUT
        )
        if limits_assets:
            return self._action_raw(
                "exit((address,uint256,uint256,uint256))",
                [[vault_address, amount, max_shares_burned, min_assets_out]],
            )
        if limits_shares:
            return self._action_raw(
                "exit((address,uint256,uint256))",
                [[vault_address, amount, max_shares_burned]],
            )
        return self._action_raw("exit((address,uint256))", [[vault_address, amount]])

    def _takes_bound(
        self, name: str, value: int | None, *, since: ERC4626SupplyFuseAbi
    ) -> bool:
        """Whether this revision encodes the bound that ``since`` added. A bound
        it cannot encode, or one left out, raises instead of being dropped."""
        if self._abi.value < since.value:
            if value is not None:
                raise ValueError(
                    f"{name} requires abi=ERC4626SupplyFuseAbi.{since.name} or newer,"
                    f" got {self._abi.name}"
                )
            return False
        if value is None:
            raise ValueError(
                f"{name} is required with abi=ERC4626SupplyFuseAbi.{self._abi.name}"
                " (pass 0 for no limit)"
            )
        self._validate_non_negative(value, name)
        return True


class ERC4626SupplyFuse(_Erc4626SupplyFuse):
    """Fuse for depositing and withdrawing from ERC-4626 tokenized vaults."""

    SIGNATURES = _SUPPLY_SIGNATURES
