"""Hyperlend fuses (market 63): supply, borrow and repay on a Hyperlend
(Aave V3 style) pool through delegatecalled fuses.

One class per contract in ``contracts/fuses/hyperlend/`` of the public
``ipor-fusion`` repository. The fuses are their own family: do not use
:class:`~ipor_fusion.fuses.aave_v3.AaveV3SupplyFuse` or
:class:`~ipor_fusion.fuses.aave_v3.AaveV3BorrowFuse` for them. The Aave V3
supply struct has an extra ``eMode`` word. ``AaveV3BorrowFuse.borrow`` and
``repay`` and ``AaveV3SupplyFuse.withdraw`` encode the same bytes as the
Hyperlend actions of the same shape. ``AaveV3SupplyFuse.supply`` (selector
``0x41b11ae7``) sent to a :class:`HyperlendRepayWithATokensFuse` repays debt
with its ``e_mode`` as the minimum repaid amount (the default is 256 raw units,
0 means no minimum), while sent to a :class:`HyperlendSupplyFuse` it reverts.

ABI (one struct argument per method, except the collateral fuse)::

    HyperlendSupplyFuse.enter((address asset, uint256 amount))
    HyperlendSupplyFuse.exit((address asset, uint256 amount))
    HyperlendBorrowFuse.enter((address asset, uint256 amount))
    HyperlendBorrowFuse.exit((address asset, uint256 amount))
    HyperlendCollateralFuse.enter(address asset)
    HyperlendCollateralFuse.exit(address asset)
    HyperlendRepayWithATokensFuse.enter((address asset, uint256 amount,
                                         uint256 minAmount))

Every action needs the asset granted as an Asset substrate
(:meth:`HyperlendSubstrates.asset`). An ``amount`` of zero is a silent no-op
in the supply, borrow and repay fuses (repay with aTokens reverts when
``min_amount`` is above zero); it is rejected here, like in the other encoders. Amounts are
clipped on-chain: a supply to the vault's balance of the asset, a withdrawal
to the aToken balance. A full repay is ``amount=MAX_UINT256``.

Which actions check the LTV limit (the effective cap is the lowest granted
MaxLtv substrate, at most the limit set in the fuse constructor, and a
position over it reverts with ``HyperlendLtvCapExceeded``): a borrow, a
collateral disable, and a withdrawal of an asset that was enabled as
collateral. Supply, repay, collateral enable and repay with aTokens are never
blocked by it. A MaxLtv substrate changes the limit only through a new
substrate grant: the FUSE_MANAGER re-grants the whole substrate list.

Instant withdraw: ``HyperlendSupplyFuse`` is also an instant withdraw fuse. An
instant withdraw entry is ``(supply fuse address, [params[0], params[1]])``,
where ``params[0]`` is the amount in the underlying asset (the vault
overwrites it) and ``params[1]`` is the asset address as a right-aligned
word, the same word as ``HyperlendSubstrates.asset(asset)``. The withdrawal is
clipped to the free liquidity of the reserve. When the asset is enabled as
collateral and the vault has debt, the LTV check runs after the withdrawal,
outside the try/catch, so an instant withdrawal that crosses the cap fails:
depending on the vault version the vault skips that entry or the whole
redemption reverts. Hyperlend enables collateral on the first supply from a
zero balance, so keep a base-asset buffer unflagged (``supply``, then
``disable_collateral``, in one ``execute``).

Status: preview, not production. The contracts behind it are under active development, the SDK follows only the official contracts (the family is whitelisted on HyperEVM), and interfaces may change or be removed between minor versions, with no backward compatibility; see ``ipor_fusion.about.PREVIEW_FEATURES``.
"""

from __future__ import annotations

from eth_typing import ChecksumAddress

from ipor_fusion.fuses.base import (
    Fuse,
    FuseAction,
    _encode_address_substrate,
    _encode_uint248_substrate,
)
from ipor_fusion.types import MAX_UINT256, Amount, Wad

# HyperlendSubstrateLib.sol: a MaxLtv word is the tag in bits 255..248, zeros in
# bits 247..64 and the cap in WAD in bits 63..0; an Asset word is a plain
# address word (tag 0x00).
HYPERLEND_ASSET_SUBSTRATE_TYPE = 0x00
HYPERLEND_MAX_LTV_SUBSTRATE_TYPE = 0x01
HYPERLEND_MAX_LTV_VALUE_BITS = 64
HYPERLEND_MAX_LTV_UPPER_BOUND = 10**18


class HyperlendSupplyFuse(Fuse):
    """Supply to and withdraw from a Hyperlend pool (``HyperlendSupplyFuse``)."""

    SIGNATURES = (
        "enter((address,uint256))",
        "exit((address,uint256))",
    )

    def supply(self, *, asset: ChecksumAddress, amount: Amount) -> FuseAction:
        """Supply ``amount`` of ``asset``, clipped to the vault's balance."""
        self._validate_address(asset, "asset")
        self._validate_amount(amount, "amount")
        return self._action_raw("enter((address,uint256))", [[asset, amount]])

    def withdraw(self, *, asset: ChecksumAddress, amount: Amount) -> FuseAction:
        """Withdraw ``amount`` of ``asset``, clipped to the aToken balance. Checks
        the LTV limit when the asset was enabled as collateral."""
        self._validate_address(asset, "asset")
        self._validate_amount(amount, "amount")
        return self._action_raw("exit((address,uint256))", [[asset, amount]])


class HyperlendBorrowFuse(Fuse):
    """Borrow from and repay a Hyperlend pool (``HyperlendBorrowFuse``), variable rate."""

    SIGNATURES = (
        "enter((address,uint256))",
        "exit((address,uint256))",
    )

    def borrow(self, *, asset: ChecksumAddress, amount: Amount) -> FuseAction:
        """Borrow ``amount`` of ``asset``; reverts when the position exceeds the LTV limit."""
        self._validate_address(asset, "asset")
        self._validate_amount(amount, "amount")
        return self._action_raw("enter((address,uint256))", [[asset, amount]])

    def repay(self, *, asset: ChecksumAddress, amount: Amount) -> FuseAction:
        """Repay ``amount`` of ``asset`` from the vault's balance; ``MAX_UINT256`` repays all."""
        self._validate_address(asset, "asset")
        self._validate_amount(amount, "amount")
        return self._action_raw("exit((address,uint256))", [[asset, amount]])


class HyperlendCollateralFuse(Fuse):
    """Toggle an asset as collateral (``HyperlendCollateralFuse``)."""

    SIGNATURES = (
        "enter(address)",
        "exit(address)",
    )

    def enable_collateral(self, *, asset: ChecksumAddress) -> FuseAction:
        """Enable ``asset`` as collateral; never blocked by the LTV limit."""
        self._validate_address(asset, "asset")
        return self._action_raw("enter(address)", [asset])

    def disable_collateral(self, *, asset: ChecksumAddress) -> FuseAction:
        """Disable ``asset`` as collateral; checks the LTV limit."""
        self._validate_address(asset, "asset")
        return self._action_raw("exit(address)", [asset])


class HyperlendRepayWithATokensFuse(Fuse):
    """Repay debt by burning the vault's aTokens (``HyperlendRepayWithATokensFuse``)."""

    SIGNATURES = ("enter((address,uint256,uint256))",)

    def repay_with_atokens(
        self, *, asset: ChecksumAddress, amount: Amount, min_amount: Amount
    ) -> FuseAction:
        """Repay the debt in ``asset`` with aTokens; ``MAX_UINT256`` lets the pool repay the whole
        debt as far as the vault's aTokens cover it.

        A ``min_amount`` above a finite ``amount`` is rejected: the pool never
        repays more than requested. The call reverts when less than ``min_amount`` was repaid. There is no
        default: zero switches the guard off, so choose it deliberately.
        """
        self._validate_address(asset, "asset")
        self._validate_amount(amount, "amount")
        self._validate_non_negative(min_amount, "min_amount")
        if amount != MAX_UINT256 and min_amount > amount:
            raise ValueError(
                f"min_amount ({min_amount}) must not exceed amount ({amount})"
            )
        return self._action_raw(
            "enter((address,uint256,uint256))", [[asset, amount, min_amount]]
        )


class HyperlendSubstrates:
    """Typed bytes32 substrate encoders for the Hyperlend market (63).

    Mirrors ``HyperlendSubstrateLib.sol``. The FUSE_MANAGER grants an Asset
    substrate for every asset the vault may supply, borrow or enable as
    collateral, and optionally MaxLtv substrates that lower the vault's LTV
    limit.
    """

    @staticmethod
    def asset(asset: ChecksumAddress) -> bytes:
        """An Asset substrate: 12 zero bytes then the 20-byte address."""
        return _encode_address_substrate(HYPERLEND_ASSET_SUBSTRATE_TYPE, asset, "asset")

    @staticmethod
    def max_ltv(max_ltv: Wad) -> bytes:
        """A MaxLtv substrate: tag ``0x01`` and the cap in WAD in the low 64
        bits. ``0`` is allowed (it blocks every borrow and, while the vault has
        debt, every collateral disable and every withdrawal of collateral-flagged
        supply); above ``10**18`` is
        rejected, like ``encodeMaxLtv``."""
        if not 0 <= max_ltv <= HYPERLEND_MAX_LTV_UPPER_BOUND:
            raise ValueError(
                f"max_ltv must be between 0 and {HYPERLEND_MAX_LTV_UPPER_BOUND}, got {max_ltv}"
            )
        return _encode_uint248_substrate(
            HYPERLEND_MAX_LTV_SUBSTRATE_TYPE, max_ltv, "max_ltv"
        )
