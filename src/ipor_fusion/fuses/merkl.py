from eth_typing import ChecksumAddress

from ipor_fusion.fuses.base import Fuse, FuseAction
from ipor_fusion.types import Amount

_CLAIM = "claim(address[],uint256[],bytes32[][],address[])"


class _MerklFuse(Fuse):
    """The claim both Merkl fuses encode. They share its selector, and only the
    deployed contract decides what the last list means."""

    def _claim(
        self,
        *,
        tokens: list[ChecksumAddress],
        amounts: list[Amount],
        proofs: list[list[str]],
        last_list: list[ChecksumAddress],
        last_list_name: str,
    ) -> FuseAction:
        self._validate_non_empty_list(tokens, "tokens")
        if len(amounts) != len(tokens) or len(proofs) != len(tokens):
            raise ValueError(
                "tokens, amounts and proofs must have equal lengths, got "
                f"{len(tokens)}, {len(amounts)}, {len(proofs)}"
            )
        for index, token in enumerate(tokens):
            self._validate_address(token, f"tokens[{index}]")
        for index, amount in enumerate(amounts):
            self._validate_amount(amount, f"amounts[{index}]")
        for index, token in enumerate(last_list):
            self._validate_address(token, f"{last_list_name}[{index}]")
        nodes = [
            self._merkle_proof(proof, f"proofs[{index}]")
            for index, proof in enumerate(proofs)
        ]
        return self._action_raw(_CLAIM, [tokens, amounts, nodes, last_list])


class MerklClaimFuse(_MerklFuse):
    """Fuse for claiming Merkl rewards paid in the claimed token itself.

    The balance delta of each claimed token goes to the RewardsClaimManager,
    except for the tokens in `do_not_transfer_to_reward_manager`, which stay on
    the PlasmaVault. For a reward that unwraps into another token use
    `MerklClaimWrapperFuse`.

    Both contracts have the same `claim` selector and give the last list opposite
    meanings, so the class must match the deployed fuse. Encoding with the wrong
    one fails no check: `MerklClaimWrapperFuse` on this contract leaves the
    `received_tokens` it names on the PlasmaVault.

    Route the action through `RewardsManager.claim_rewards(...)`, not
    `PlasmaVault.execute(...)`.
    """

    SIGNATURES = (_CLAIM,)

    def claim(
        self,
        *,
        tokens: list[ChecksumAddress],
        amounts: list[Amount],
        proofs: list[list[str]],
        do_not_transfer_to_reward_manager: list[ChecksumAddress] | None = None,
    ) -> FuseAction:
        """Claim the cumulative `amounts` of `tokens` with merkle `proofs`. By
        default every claimed token goes to the RewardsClaimManager."""
        return self._claim(
            tokens=tokens,
            amounts=amounts,
            proofs=proofs,
            last_list=do_not_transfer_to_reward_manager or [],
            last_list_name="do_not_transfer_to_reward_manager",
        )


class MerklClaimWrapperFuse(_MerklFuse):
    """Fuse for claiming self-unwrapping Merkl rewards.

    Handles rewards where the claimed token (a wrapper) unwraps on transfer
    into one or more different "received" tokens — e.g. an aToken wrapper that
    unwraps into the rebasing Aave aToken. Unlike `MerklClaimFuse`, the balance
    delta is measured on the caller-supplied `received_tokens` (the final
    tokens that actually land on the vault), and every positive delta is
    forwarded to the RewardsClaimManager. List every token the wrapper pays out:
    one left out stays on the PlasmaVault, which inflates share price when the
    token is a market substrate. `MerklClaimFuse` has the same `claim` selector and reads
    the last list as the tokens to leave on the vault, so pick the class that
    matches the deployed fuse.

    On-chain constraints (`rewards_fuses/merkl/MerklClaimWrapperFuse.sol`):
      - each received token must be granted as a substrate-as-asset on the
        fuse's market (`IporFusionMarkets.MERKL`), otherwise the claim reverts
        with `MerklClaimWrapperFuseUnsupportedReceivedToken`;
      - route the action through `RewardsManager.claim_rewards(...)`, not
        `PlasmaVault.execute(...)` — the fuse must run in the vault context
        with a configured RewardsClaimManager.
    """

    SIGNATURES = (_CLAIM,)

    def claim(
        self,
        *,
        tokens: list[ChecksumAddress],
        amounts: list[Amount],
        proofs: list[list[str]],
        received_tokens: list[ChecksumAddress],
    ) -> FuseAction:
        """Claim `amounts` of wrapper `tokens` with merkle `proofs`, then
        forward the `received_tokens` balance deltas to the RewardsClaimManager.
        """
        self._validate_non_empty_list(received_tokens, "received_tokens")
        return self._claim(
            tokens=tokens,
            amounts=amounts,
            proofs=proofs,
            last_list=received_tokens,
            last_list_name="received_tokens",
        )
