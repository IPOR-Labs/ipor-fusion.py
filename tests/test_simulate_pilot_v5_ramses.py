"""PILOT v5 (Arbitrum) — Ramses V2 LP positions via `eth_simulateV1`.

Mirrors `test_execute_pilot_v5_ramses.py`. Three of four flows ported here:
open new position, decrease+collect+close (two-step for token_id), increase
liquidity (two-step). The fourth test (claim rewards) uses `move_time(MONTH)` —
multi-block already supported, but reward emissions depend on epoch-aligned
state that may not match exact assertions across forks; left as TODO.
"""

from __future__ import annotations

import logging

import pytest
from _simulate import assert_all_success
from addresses import (
    ARBITRUM_RAM_TOKEN,
    ARBITRUM_USDC,
    ARBITRUM_USDT,
    ARBITRUM_XRAM_TOKEN,
)
from constants import (
    ANVIL_WALLET,
    ARBITRUM_PILOT_V5_PLASMA_VAULT,
    ARBITRUM_RAMSES_CLAIM_FUSE,
    ARBITRUM_RAMSES_V2_COLLECT_FUSE,
    ARBITRUM_RAMSES_V2_MODIFY_POSITION_FUSE,
    ARBITRUM_RAMSES_V2_NEW_POSITION_FUSE,
    ARBITRUM_UNISWAP_V3_SWAP_FUSE,
    MONTH,
)
from eth_abi import decode as abi_decode
from eth_utils import keccak
from hexbytes import HexBytes

from ipor_fusion import (
    ERC20,
    AccessManager,
    PlasmaVault,
    RewardsManager,
    Roles,
    VaultSimulator,
    Web3Context,
)
from ipor_fusion.fuses import (
    RamsesClaimFuse,
    RamsesV2CollectFuse,
    RamsesV2ModifyPositionFuse,
    RamsesV2NewPositionFuse,
    UniswapV3SwapFuse,
)
from ipor_fusion.types import ChainId

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

PINNED_BLOCK = 261946538  # mirrors anvil.reset_fork(...)
DEADLINE_OFFSET = 100000


def _setup_alpha(sim, access_manager, owner):
    sim.add_call(
        call=access_manager.grant_role(Roles.ALPHA_ROLE, ANVIL_WALLET, 0),
        from_=owner,
    )


def _extract_ramses_new_position(execute_logs):
    """Decode RamsesV2NewPositionFuseEnter event. Returns (token_id, liquidity)."""
    target_topic = HexBytes(
        keccak(
            text=(
                "RamsesV2NewPositionFuseEnter(address,uint256,uint128,uint256,"
                "uint256,address,address,uint24,int24,int24)"
            )
        )
    )
    for log_dict in execute_logs:
        topics = log_dict.get("topics") or []
        if topics and HexBytes(topics[0]) == target_topic:
            data = HexBytes(log_dict["data"])
            decoded = tuple(
                abi_decode(
                    [
                        "address",
                        "uint256",
                        "uint128",
                        "uint256",
                        "uint256",
                        "address",
                        "address",
                        "uint24",
                        "int24",
                        "int24",
                    ],
                    bytes(data),
                )
            )
            return decoded[1], decoded[2]
    raise AssertionError("RamsesV2NewPositionFuseEnter event not found in logs")


def test_simulate_open_new_position_ramses_v2(web3_arb):
    """Swap USDC→USDT then mint a Ramses V2 LP position."""
    block_hex = hex(PINNED_BLOCK)
    ctx = Web3Context(web3=web3_arb, chain_id=ChainId(web3_arb.eth.chain_id)).at_block(
        PINNED_BLOCK
    )

    vault_address = ARBITRUM_PILOT_V5_PLASMA_VAULT
    plasma_vault = PlasmaVault(vault_address)
    access_manager = AccessManager(plasma_vault.get_access_manager_address().call(ctx))
    owner = access_manager.read_owner(ctx)
    usdc = ERC20(ARBITRUM_USDC)
    usdt = ERC20(ARBITRUM_USDT)
    deadline = int(web3_arb.eth.get_block(PINNED_BLOCK)["timestamp"]) + DEADLINE_OFFSET

    uniswap_swap = UniswapV3SwapFuse(ARBITRUM_UNISWAP_V3_SWAP_FUSE)
    ramses_new_pos = RamsesV2NewPositionFuse(ARBITRUM_RAMSES_V2_NEW_POSITION_FUSE)

    sim = VaultSimulator(
        web3=web3_arb, vault=vault_address, alpha=ANVIL_WALLET, block=block_hex
    )
    _setup_alpha(sim, access_manager, owner)
    sim.execute(
        [
            uniswap_swap.swap(
                token_in=ARBITRUM_USDC,
                token_out=ARBITRUM_USDT,
                fee=100,
                amount_in=int(500e6),
                min_amount_out=0,
            )
        ]
    )
    usdc_after_swap = sim.observe(usdc.balance_of(vault_address))
    usdt_after_swap = sim.observe(usdt.balance_of(vault_address))
    sim.execute(
        [
            ramses_new_pos.new_position(
                token0=ARBITRUM_USDC,
                token1=ARBITRUM_USDT,
                fee=50,
                tick_lower=-100,
                tick_upper=100,
                amount0_desired=int(499e6),
                amount1_desired=int(499e6),
                amount0_min=0,
                amount1_min=0,
                deadline=deadline,
                ve_ram_token_id=0,
            )
        ]
    )
    usdc_after_new = sim.observe(usdc.balance_of(vault_address))
    usdt_after_new = sim.observe(usdt.balance_of(vault_address))
    result = sim.run()

    assert_all_success(result)
    assert usdc_after_new.value - usdc_after_swap.value == -456_205368
    assert usdt_after_new.value - usdt_after_swap.value == -499_000000


def _build_ramses_open_sim(web3_arb, ctx, vault_address, deadline, amount_desired):
    """Build a sim that swaps USDC→USDT and opens a Ramses position with given amounts."""
    plasma_vault = PlasmaVault(vault_address)
    access_manager = AccessManager(plasma_vault.get_access_manager_address().call(ctx))
    owner = access_manager.read_owner(ctx)

    uniswap_swap = UniswapV3SwapFuse(ARBITRUM_UNISWAP_V3_SWAP_FUSE)
    ramses_new_pos = RamsesV2NewPositionFuse(ARBITRUM_RAMSES_V2_NEW_POSITION_FUSE)

    sim = VaultSimulator(
        web3=web3_arb,
        vault=vault_address,
        alpha=ANVIL_WALLET,
        block=hex(PINNED_BLOCK),
    )
    _setup_alpha(sim, access_manager, owner)
    sim.execute(
        [
            uniswap_swap.swap(
                token_in=ARBITRUM_USDC,
                token_out=ARBITRUM_USDT,
                fee=100,
                amount_in=int(500e6),
                min_amount_out=0,
            ),
            ramses_new_pos.new_position(
                token0=ARBITRUM_USDC,
                token1=ARBITRUM_USDT,
                fee=50,
                tick_lower=-100,
                tick_upper=100,
                amount0_desired=amount_desired,
                amount1_desired=amount_desired,
                amount0_min=0,
                amount1_min=0,
                deadline=deadline,
                ve_ram_token_id=0,
            ),
        ]
    )
    return sim


def test_simulate_collect_all_after_decrease_liquidity(web3_arb):
    """Open Ramses position → decrease liquidity → collect → close. Two-step sim."""
    ctx = Web3Context(web3=web3_arb, chain_id=ChainId(web3_arb.eth.chain_id)).at_block(
        PINNED_BLOCK
    )

    vault_address = ARBITRUM_PILOT_V5_PLASMA_VAULT
    deadline = int(web3_arb.eth.get_block(PINNED_BLOCK)["timestamp"]) + DEADLINE_OFFSET
    usdc = ERC20(ARBITRUM_USDC)
    usdt = ERC20(ARBITRUM_USDT)

    # Step 1: extract token_id from new_position event logs
    sim1 = _build_ramses_open_sim(web3_arb, ctx, vault_address, deadline, int(499e6))
    result1 = sim1.run()
    assert_all_success(result1)
    new_token_id, liquidity = _extract_ramses_new_position(result1.execute_logs)
    log.info("minted ramses token_id=%s liquidity=%s", new_token_id, liquidity)

    # Step 2: replay + decrease + collect + close
    ramses_modify = RamsesV2ModifyPositionFuse(ARBITRUM_RAMSES_V2_MODIFY_POSITION_FUSE)
    ramses_collect = RamsesV2CollectFuse(ARBITRUM_RAMSES_V2_COLLECT_FUSE)
    ramses_new_pos = RamsesV2NewPositionFuse(ARBITRUM_RAMSES_V2_NEW_POSITION_FUSE)

    sim2 = _build_ramses_open_sim(web3_arb, ctx, vault_address, deadline, int(499e6))
    sim2.execute(
        [
            ramses_modify.decrease_liquidity(
                token_id=new_token_id,
                liquidity=liquidity,
                amount0_min=0,
                amount1_min=0,
                deadline=deadline,
            )
        ]
    )
    usdc_before_collect = sim2.observe(usdc.balance_of(vault_address))
    usdt_before_collect = sim2.observe(usdt.balance_of(vault_address))
    sim2.execute([ramses_collect.collect([new_token_id])])
    usdc_after_collect = sim2.observe(usdc.balance_of(vault_address))
    usdt_after_collect = sim2.observe(usdt.balance_of(vault_address))
    sim2.execute([ramses_new_pos.close_position([new_token_id])])
    result2 = sim2.run()

    assert_all_success(result2)
    usdc_change = usdc_after_collect.value - usdc_before_collect.value
    usdt_change = usdt_after_collect.value - usdt_before_collect.value
    assert usdc_change == 456205367
    assert usdt_change == 498999999


def test_simulate_increase_liquidity(web3_arb):
    """Open Ramses position → increase liquidity. Two-step."""
    ctx = Web3Context(web3=web3_arb, chain_id=ChainId(web3_arb.eth.chain_id)).at_block(
        PINNED_BLOCK
    )

    vault_address = ARBITRUM_PILOT_V5_PLASMA_VAULT
    deadline = int(web3_arb.eth.get_block(PINNED_BLOCK)["timestamp"]) + DEADLINE_OFFSET
    usdc = ERC20(ARBITRUM_USDC)
    usdt = ERC20(ARBITRUM_USDT)

    # Step 1: extract token_id from event
    sim1 = _build_ramses_open_sim(web3_arb, ctx, vault_address, deadline, int(300e6))
    result1 = sim1.run()
    assert_all_success(result1)
    new_token_id, _ = _extract_ramses_new_position(result1.execute_logs)
    log.info("minted ramses token_id=%s", new_token_id)

    # Step 2: replay + increase
    ramses_modify = RamsesV2ModifyPositionFuse(ARBITRUM_RAMSES_V2_MODIFY_POSITION_FUSE)

    sim2 = _build_ramses_open_sim(web3_arb, ctx, vault_address, deadline, int(300e6))
    usdc_before = sim2.observe(usdc.balance_of(vault_address))
    usdt_before = sim2.observe(usdt.balance_of(vault_address))
    sim2.execute(
        [
            ramses_modify.increase_liquidity(
                token0=ARBITRUM_USDC,
                token1=ARBITRUM_USDT,
                token_id=new_token_id,
                amount0_desired=int(99e6),
                amount1_desired=int(99e6),
                amount0_min=0,
                amount1_min=0,
                deadline=deadline,
            )
        ]
    )
    usdc_after = sim2.observe(usdc.balance_of(vault_address))
    usdt_after = sim2.observe(usdt.balance_of(vault_address))
    result2 = sim2.run()

    assert_all_success(result2)
    usdc_change = usdc_after.value - usdc_before.value
    usdt_change = usdt_after.value - usdt_before.value
    assert usdc_change == -90_509683
    assert usdt_change == -99_000000


def test_simulate_claim_rewards_after_one_month(web3_arb):
    """Open Ramses LP position, advance 1 month, claim RAM rewards.

    Simplified port of `test_should_claim_rewards_from_ramses_v2_swap_and_transfer`.
    The original then swaps RAM→USDC via universal router (off-vault user action)
    and exercises rewards manager vesting; we keep just the claim step which is
    the core invariant: time advancement on a Ramses position accrues claimable
    RAM rewards. Two-step sim: extract token_id from new position event, then
    replay setup + multi-block move-time + claim.
    """
    ctx = Web3Context(web3=web3_arb, chain_id=ChainId(web3_arb.eth.chain_id)).at_block(
        PINNED_BLOCK
    )

    vault_address = ARBITRUM_PILOT_V5_PLASMA_VAULT
    plasma_vault = PlasmaVault(vault_address)
    access_manager = AccessManager(plasma_vault.get_access_manager_address().call(ctx))
    rewards = RewardsManager(plasma_vault.get_rewards_claim_manager_address().call(ctx))
    owner = access_manager.read_owner(ctx)
    ram = ERC20(ARBITRUM_RAM_TOKEN)
    xram = ERC20(ARBITRUM_XRAM_TOKEN)
    deadline = int(web3_arb.eth.get_block(PINNED_BLOCK)["timestamp"]) + DEADLINE_OFFSET

    # Step 1: extract token_id from event
    sim1 = _build_ramses_open_sim(web3_arb, ctx, vault_address, deadline, int(499e6))
    result1 = sim1.run()
    assert_all_success(result1)
    new_token_id, _ = _extract_ramses_new_position(result1.execute_logs)
    log.info("minted ramses token_id=%s", new_token_id)

    # Step 2: replay + multi-block month-shift + claim
    ramses_claim = RamsesClaimFuse(ARBITRUM_RAMSES_CLAIM_FUSE)

    sim2 = _build_ramses_open_sim(web3_arb, ctx, vault_address, deadline, int(499e6))
    # Original test grants additional roles so claim_rewards can be called
    sim2.add_call(
        call=access_manager.grant_role(Roles.CLAIM_REWARDS_ROLE, ANVIL_WALLET, 0),
        from_=owner,
    )
    sim2.add_call(
        call=access_manager.grant_role(Roles.TRANSFER_REWARDS_ROLE, ANVIL_WALLET, 0),
        from_=owner,
    )

    # +1 month of time accumulation for reward emission
    sim2.next_block(time_shift_seconds=MONTH)

    ram_before_claim = sim2.observe(ram.balance_of(rewards.address))
    xram_before_claim = sim2.observe(xram.balance_of(rewards.address))

    claim_action = ramses_claim.claim(
        token_ids=[new_token_id],
        token_rewards=[[ARBITRUM_RAM_TOKEN, ARBITRUM_XRAM_TOKEN]],
    )
    sim2.execute_call(call=rewards.claim_rewards([claim_action]))

    ram_after_claim = sim2.observe(ram.balance_of(rewards.address))
    xram_after_claim = sim2.observe(xram.balance_of(rewards.address))

    result2 = sim2.run()
    assert_all_success(result2)

    # Core invariant: at least one of the reward tokens accrued
    ram_diff = ram_after_claim.value - ram_before_claim.value
    xram_diff = xram_after_claim.value - xram_before_claim.value
    log.info("ram_diff=%s xram_diff=%s", ram_diff, xram_diff)
    assert ram_diff > 0 or xram_diff > 0, (
        "claim_rewards moved no RAM and no XRAM into the rewards manager"
    )


@pytest.mark.parametrize("side", ["token0", "token1"])
def test_simulate_single_sided_liquidity(web3_arb, side):
    """A range beside the current price is minted and increased with one token:
    USDC above the price, USDT below it."""
    ctx = Web3Context(web3=web3_arb, chain_id=ChainId(web3_arb.eth.chain_id)).at_block(
        PINNED_BLOCK
    )
    vault_address = ARBITRUM_PILOT_V5_PLASMA_VAULT
    access_manager = AccessManager(
        PlasmaVault(vault_address).get_access_manager_address().call(ctx)
    )
    owner = access_manager.read_owner(ctx)
    deadline = int(web3_arb.eth.get_block(PINNED_BLOCK)["timestamp"]) + DEADLINE_OFFSET
    usdc = ERC20(ARBITRUM_USDC)
    usdt = ERC20(ARBITRUM_USDT)
    tick_lower, tick_upper = (50, 100) if side == "token0" else (-100, -50)
    amounts = {
        "amount0_desired": int(100e6) if side == "token0" else 0,
        "amount1_desired": int(100e6) if side == "token1" else 0,
    }

    def _build_mint_sim():
        sim = VaultSimulator(
            web3=web3_arb,
            vault=vault_address,
            alpha=ANVIL_WALLET,
            block=hex(PINNED_BLOCK),
        )
        _setup_alpha(sim, access_manager, owner)
        swap = UniswapV3SwapFuse(ARBITRUM_UNISWAP_V3_SWAP_FUSE).swap(
            token_in=ARBITRUM_USDC,
            token_out=ARBITRUM_USDT,
            fee=100,
            amount_in=int(500e6),
            min_amount_out=0,
        )
        sim.execute([swap])
        before = [
            sim.observe(token.balance_of(vault_address)) for token in (usdc, usdt)
        ]
        mint = RamsesV2NewPositionFuse(
            ARBITRUM_RAMSES_V2_NEW_POSITION_FUSE
        ).new_position(
            token0=ARBITRUM_USDC,
            token1=ARBITRUM_USDT,
            fee=50,
            tick_lower=tick_lower,
            tick_upper=tick_upper,
            **amounts,
            amount0_min=0,
            amount1_min=0,
            deadline=deadline,
            ve_ram_token_id=0,
        )
        sim.execute([mint])
        return sim, before

    # Step 1: extract token_id
    result1 = _build_mint_sim()[0].run()
    assert_all_success(result1)
    token_id, liquidity = _extract_ramses_new_position(result1.execute_logs)
    assert liquidity > 0

    # Step 2: replay + increase
    sim2, before = _build_mint_sim()
    increase = RamsesV2ModifyPositionFuse(
        ARBITRUM_RAMSES_V2_MODIFY_POSITION_FUSE
    ).increase_liquidity(
        token0=ARBITRUM_USDC,
        token1=ARBITRUM_USDT,
        token_id=token_id,
        **amounts,
        amount0_min=0,
        amount1_min=0,
        deadline=deadline,
    )
    sim2.execute([increase])
    after = [sim2.observe(token.balance_of(vault_address)) for token in (usdc, usdt)]
    assert_all_success(sim2.run())

    # The mint and the increase each round the token they take up to a unit.
    spent = [b.value - a.value for b, a in zip(before, after, strict=True)]
    taken, untouched = spent if side == "token0" else reversed(spent)
    assert int(200e6) - 2 <= taken <= int(200e6)
    assert untouched == 0
