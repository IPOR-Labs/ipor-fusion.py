from collections.abc import Sequence
from dataclasses import dataclass

from eth_typing import ChecksumAddress
from eth_utils import to_checksum_address
from web3.types import Timestamp

from ipor_fusion.core.contract import Call, ContractWrapper
from ipor_fusion.core.fuse_action import FuseAction
from ipor_fusion.types import Amount, FuseAddress, Period


@dataclass(slots=True)
class VestingData:
    """Snapshot of reward vesting schedule from the on-chain manager."""

    vesting_time: Timestamp
    update_balance_timestamp: Timestamp
    transferred_tokens: Amount
    last_update_balance: Amount


def _vesting_data_decoder(value: tuple[int, int, int, int]) -> VestingData:
    vesting_time, update_balance_timestamp, transferred_tokens, last_update_balance = (
        value
    )
    return VestingData(
        vesting_time=Timestamp(vesting_time),
        update_balance_timestamp=Timestamp(update_balance_timestamp),
        transferred_tokens=Amount(transferred_tokens),
        last_update_balance=Amount(last_update_balance),
    )


def _fuse_list_decoder(value: tuple[str, ...]) -> list[FuseAddress]:
    return [FuseAddress(to_checksum_address(item)) for item in value]


class RewardsManager(ContractWrapper):
    """Manager for claiming and transferring rewards from PlasmaVault."""

    def transfer(
        self, asset: ChecksumAddress, to: ChecksumAddress, amount: Amount
    ) -> Call[None]:
        return self._write("transfer(address,address,uint256)", asset, to, amount)

    def balance_of(self) -> Call[Amount]:
        return self._view("balanceOf()", output_types=["uint256"], decoder=Amount)

    def get_vesting_data(self) -> Call[VestingData]:
        return self._view(
            "getVestingData()",
            output_types=["(uint32,uint32,uint128,uint128)"],
            decoder=_vesting_data_decoder,
        )

    def get_rewards_fuses(self) -> Call[list[FuseAddress]]:
        return self._view(
            "getRewardsFuses()",
            output_types=["address[]"],
            decoder=_fuse_list_decoder,
        )

    def is_reward_fuse_supported(self, fuse: FuseAddress) -> Call[bool]:
        return self._view("isRewardFuseSupported(address)", fuse, output_types=["bool"])

    def add_reward_fuses(self, fuses: Sequence[FuseAddress]) -> Call[None]:
        """FUSE_MANAGER-only: register reward fuses executable via claimRewards."""
        return self._write("addRewardFuses(address[])", fuses)

    def claim_rewards(self, claims: list[FuseAction]) -> Call[None]:
        data = FuseAction.encode_execute_payload(
            claims, "claimRewards((address,bytes)[])"
        )
        return Call(to=self._address, data=data)

    def update_balance(self) -> Call[None]:
        return self._write("updateBalance()")

    def transfer_vested_tokens_to_vault(self) -> Call[None]:
        """Move the vested part (`balance_of`) to the vault; a no-op at zero."""
        return self._write("transferVestedTokensToVault()")

    def remove_reward_fuses(self, fuses: Sequence[FuseAddress]) -> Call[None]:
        return self._write("removeRewardFuses(address[])", fuses)

    def setup_vesting_time(self, vesting_time: Period) -> Call[None]:
        """The vesting duration of claimed rewards. Mid-vesting it reverts
        ``UnsafeVestingTime`` when the new duration would vest less than was
        already transferred; `update_balance` first resets the curve."""
        return self._write("setupVestingTime(uint256)", vesting_time)
