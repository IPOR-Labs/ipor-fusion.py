from eth_typing import ChecksumAddress

from ipor_fusion.fuses.base import Fuse, FuseAction
from ipor_fusion.types import Amount

# The fuse passes every value that fits in uint8 to the pool's setUserEMode, zero
# (no e-mode) included, and ignores anything larger.
AAVE_V3_KEEP_E_MODE = 256


class AaveV3SupplyFuse(Fuse):
    """Fuse for supplying and withdrawing assets on Aave V3."""

    SIGNATURES = (
        "enter((address,uint256,uint256))",
        "exit((address,uint256))",
    )

    def supply(
        self,
        *,
        asset: ChecksumAddress,
        amount: Amount,
        e_mode: int = AAVE_V3_KEEP_E_MODE,
    ) -> FuseAction:
        """Supply ``amount`` of ``asset``.

        ``e_mode`` applies to the whole position of the vault on the pool, not to
        this supply. The default leaves it as it is; 1 to 255 selects that
        category and 0 turns e-mode off. A vault that borrowed in e-mode loses its
        higher liquidation threshold that way, or the supply reverts.
        """
        self._validate_address(asset, "asset")
        self._validate_amount(amount, "amount")
        return self._action_raw(
            "enter((address,uint256,uint256))",
            [[asset, amount, e_mode]],
        )

    def withdraw(self, *, asset: ChecksumAddress, amount: Amount) -> FuseAction:
        self._validate_address(asset, "asset")
        self._validate_amount(amount, "amount")
        return self._action_raw("exit((address,uint256))", [[asset, amount]])


class AaveV3BorrowFuse(Fuse):
    """Fuse for borrowing and repaying assets on Aave V3."""

    SIGNATURES = (
        "enter((address,uint256))",
        "exit((address,uint256))",
    )

    def borrow(self, *, asset: ChecksumAddress, amount: Amount) -> FuseAction:
        self._validate_address(asset, "asset")
        self._validate_amount(amount, "amount")
        return self._action_raw("enter((address,uint256))", [[asset, amount]])

    def repay(self, *, asset: ChecksumAddress, amount: Amount) -> FuseAction:
        self._validate_address(asset, "asset")
        self._validate_amount(amount, "amount")
        return self._action_raw("exit((address,uint256))", [[asset, amount]])
