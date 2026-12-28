from eth_typing import ChecksumAddress

from ipor_fusion.fuses.base import StakeFuse
from ipor_fusion.fuses.erc4626 import _SUPPLY_SIGNATURES, _Erc4626SupplyFuse
from ipor_fusion.types import FuseAddress


class FluidInstadappSupplyFuse(_Erc4626SupplyFuse):
    """Fuse for supplying and withdrawing assets on Fluid Instadapp vaults.

    The deployed contract is an Erc4626SupplyFuse, so ``abi`` and the slippage
    bounds are those of `ERC4626SupplyFuse`.
    """

    SIGNATURES = _SUPPLY_SIGNATURES


class FluidInstadappStakingFuse(StakeFuse):
    """Fuse for staking and unstaking on Fluid Instadapp staking contracts."""

    def __init__(
        self,
        fuse_address: FuseAddress,
        staking_address: ChecksumAddress,
    ):
        super().__init__(fuse_address, staking_address)
