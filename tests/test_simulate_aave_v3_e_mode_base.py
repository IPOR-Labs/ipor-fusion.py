"""An Aave V3 supply changes the e-mode of the whole vault only when asked to."""

from __future__ import annotations

from _simulate import assert_all_success
from addresses import BASE_WSTETH
from constants import ANVIL_WALLET, BASE_AAVE_V3_SUPPLY_FUSE
from eth_abi import encode
from eth_utils import function_signature_to_4byte_selector
from web3 import Web3

from ipor_fusion import (
    ERC20,
    AccessManager,
    Call,
    PlasmaVault,
    Roles,
    VaultSimulator,
    Web3Context,
)
from ipor_fusion.fuses import AaveV3SupplyFuse
from ipor_fusion.types import Amount, ChainId

AAVE_POOL = Web3.to_checksum_address("0xA238Dd80C259a72e81d7e4664a9801593F98d1c5")
ATOMIST = Web3.to_checksum_address("0xF6a9bd8F6DC537675D499Ac1CA14f2c55d8b5569")
VAULT_ADDRESS = Web3.to_checksum_address("0xc4c00d8b323f37527eeda27c87412378be9f68ec")
WSTETH_HOLDER = Web3.to_checksum_address("0xf0bb20865277aBd641a307eCe5Ee04E79073416C")
DEPOSIT = Amount(10**18)
PINNED_BLOCK = 30431901


def test_simulate_default_supply_keeps_the_vault_e_mode(web3_base):
    ctx = Web3Context(
        web3=web3_base, chain_id=ChainId(web3_base.eth.chain_id)
    ).at_block(PINNED_BLOCK)
    vault = PlasmaVault(VAULT_ADDRESS)
    manager = AccessManager(vault.get_access_manager_address().call(ctx))
    fuse = AaveV3SupplyFuse(BASE_AAVE_V3_SUPPLY_FUSE)
    amount = Amount(DEPOSIT // 4)
    user_e_mode = Call(
        to=AAVE_POOL,
        data=function_signature_to_4byte_selector("getUserEMode(address)")
        + encode(["address"], [VAULT_ADDRESS]),
        output_types=["uint256"],
    )

    sim = VaultSimulator(
        web3=web3_base,
        vault=VAULT_ADDRESS,
        alpha=ANVIL_WALLET,
        block=hex(PINNED_BLOCK),
    )
    for role, account in (
        (Roles.ALPHA_ROLE, ANVIL_WALLET),
        (Roles.WHITELIST_ROLE, WSTETH_HOLDER),
    ):
        sim.add_call(call=manager.grant_role(role, account, 0), from_=ATOMIST)
    sim.add_call(
        call=ERC20(BASE_WSTETH).approve(VAULT_ADDRESS, DEPOSIT), from_=WSTETH_HOLDER
    )
    sim.add_call(call=vault.deposit(DEPOSIT, WSTETH_HOLDER), from_=WSTETH_HOLDER)

    sim.execute([fuse.supply(asset=BASE_WSTETH, amount=amount, e_mode=1)])
    selected = sim.observe(user_e_mode)
    sim.execute([fuse.supply(asset=BASE_WSTETH, amount=amount)])
    kept = sim.observe(user_e_mode)
    sim.execute([fuse.supply(asset=BASE_WSTETH, amount=amount, e_mode=0)])
    disabled = sim.observe(user_e_mode)

    assert_all_success(sim.run())
    assert (selected.value, kept.value, disabled.value) == (1, 1, 0)
