"""Merkl reward claim on Ethereum via `eth_simulateV1`, the usage example for
`MerklClaimFuse`.

The amount and proof come from a successful production claim, transaction
0x168dab6d4c29eb46ed14c31b6e64fb2f5bca433600725aa1c0c3a142993f917a (block
26484478), replayed one block earlier: a Merkl proof holds only against the root
active at the block, and the claimed amount is cumulative.
"""

from __future__ import annotations

import hashlib

import pytest
from _simulate import assert_all_success
from constants import ETHEREUM_MERKL_CLAIM_FUSE
from eth_utils import to_checksum_address

from ipor_fusion import (
    ERC20,
    FuseAction,
    MerklClaimFuse,
    MerklClaimWrapperFuse,
    RewardsManager,
    VaultSimulator,
)
from ipor_fusion.core.rpc import RpcClient
from ipor_fusion.types import Amount

VAULT = to_checksum_address("0xb9e806e8f2d94c015ffefa90cd24ecce18f1663c")
REWARDS_MANAGER = to_checksum_address("0x228590e9236881282c2e7817b62240db4439ba4d")
ALPHA = to_checksum_address("0xad34f0feec06684d86a6a18ee6250beb588d956d")
TOKEN = to_checksum_address("0x6440f144b7e50d6a8439336510312d2f54beb01d")

PINNED_BLOCK = 26484477
CUMULATIVE_AMOUNT = Amount(4812424673598913968149)
# What the production claim paid out: its Claimed event on the distributor.
PAID_OUT = 0x372C2C93EA08F3671

PROOF: list[str] = [
    "0x0d0c89ddd8322fabe4f735a1f190763cb5e1588fcf626919c865869c7cb1741a",
    "0xdcfbeae78cbc04a2884ab215fef345c84a352cddd96eac516b51b9dd9f9758e1",
    "0x9e7d0109de64381a6c8fdbbcfb51ced3a55c36f5eeaa9f5a648e3fd82a5f5bd9",
    "0xb0ed338b5ae235b00bffcbafd51f5f9865508dabe3211de8eff940c7bed37027",
    "0xe43a00ed48bbce4a63ccd51c71706148af4562e5299dab187fe8e645764c314c",
    "0x8ee6f58651551768f287d530126f36b5b379a2cf15a7a3c8694ffd72c74a7a6e",
    "0xd0bda38046d4799d9c7faa90e7d4fedcfc6515ef93e3ee28e448794d0546d715",
    "0xc2a2463d424921e996297eab04b85fb816acdd539de192cf57ab9e6cec0156a9",
    "0x8e2f4259a91a0a79bd609a474a9436e1afb4571c53f833de34fde9d32cb4d7ac",
    "0x0a967820ef8597abb4456b9aa78f62174088f30ddbb46904249ebcda4870564d",
    "0x13fb6bc2c2bc48b05a37bf99ac606f079d5f06842db7bb4bb7d70cd3ff5d7fbd",
    "0x77468adcbca45895ef2dac8ad83d0c28121f4ab87bff7b0883fe5240142a3137",
    "0x22fcb6a05b25a4ee61578bf71f0cc909f97da072522239a31193ca26d8f7c3d8",
    "0x6e283bf22a8fa3ffe4a0704121f76903b40565b65e16fdcdde6497e59797e7af",
    "0x4bbcc19fa56920577d93588a5f29c5bfb5f1d543c17ae060123b9a63f4318369",
    "0xfa430d1ec63b6e5284459ac0a51dd8faa514cc8bceb3c44b41f0b5146fe37771",
    "0xb56d263b5b6e737f1fd0d06a2e5e1084d15d6b67751ba7b4b057ab52f5921a8d",
    "0xb97062df3523c73bfa45010d99bfff246edc3dee9c4d8fa41e7277f379e5a4dd",
    "0xf063ff68c3200b9ddd0dc3466dd2325a5533b51a99ac80654645059e9741b359",
]

PLAIN = MerklClaimFuse(ETHEREUM_MERKL_CLAIM_FUSE).claim(
    tokens=[TOKEN], amounts=[CUMULATIVE_AMOUNT], proofs=[PROOF]
)
KEPT = MerklClaimFuse(ETHEREUM_MERKL_CLAIM_FUSE).claim(
    tokens=[TOKEN],
    amounts=[CUMULATIVE_AMOUNT],
    proofs=[PROOF],
    do_not_transfer_to_reward_manager=[TOKEN],
)


def test_claim_matches_the_production_calldata():
    assert len(PLAIN.data) == 996
    assert hashlib.sha256(PLAIN.data).hexdigest() == (
        "233512ca88feb47862328a2d41fd8bdf97372eaba2fcae57a8229bf924082066"
    )


def test_the_wrapper_class_encodes_the_claim_that_keeps_the_tokens():
    """Why the class must match the deployed fuse: `received_tokens`, which the
    wrapper fuse forwards, are the tokens this fuse leaves on the vault."""
    wrapper = MerklClaimWrapperFuse(ETHEREUM_MERKL_CLAIM_FUSE).claim(
        tokens=[TOKEN],
        amounts=[CUMULATIVE_AMOUNT],
        proofs=[PROOF],
        received_tokens=[TOKEN],
    )
    assert wrapper == KEPT


@pytest.mark.parametrize(
    ("action", "to_manager", "to_vault"),
    [(PLAIN, PAID_OUT, 0), (KEPT, 0, PAID_OUT)],
    ids=["forwarded", "kept"],
)
def test_simulate_merkl_claim(
    rpc_eth: RpcClient, action: FuseAction, to_manager: int, to_vault: int
):
    sim = VaultSimulator(rpc=rpc_eth, vault=VAULT, alpha=ALPHA, block=hex(PINNED_BLOCK))
    token = ERC20(TOKEN)
    manager_before = sim.observe(token.balance_of(REWARDS_MANAGER))
    vault_before = sim.observe(token.balance_of(VAULT))
    sim.execute_call(call=RewardsManager(REWARDS_MANAGER).claim_rewards([action]))
    manager_after = sim.observe(token.balance_of(REWARDS_MANAGER))
    vault_after = sim.observe(token.balance_of(VAULT))

    assert_all_success(sim.run())
    assert manager_after.value - manager_before.value == to_manager
    assert vault_after.value - vault_before.value == to_vault
