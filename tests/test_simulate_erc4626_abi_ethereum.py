"""ERC-4626 supply and withdraw on a MIN_ASSETS_OUT fuse via `eth_simulateV1`.

The withdraw is the first action of a production batch, transaction
0xf49c403dcc7de56fab437e9df506b065f6095ddff5c2d97c6438a11ca390efc4 (block
26645438), simulated one block earlier.
"""

from __future__ import annotations

from _simulate import assert_all_success
from constants import ETHEREUM_ERC4626_SUPPLY_FUSE_MARKET_1
from eth_utils import to_checksum_address

from ipor_fusion import (
    ERC20,
    ERC4626SupplyFuse,
    ERC4626SupplyFuseAbi,
    FuseAction,
    SimulationResult,
    VaultSimulator,
)
from ipor_fusion.core.rpc import RpcClient
from ipor_fusion.types import MAX_UINT256, Amount, Shares

VAULT = to_checksum_address("0x62038a49f340e97593599f9e03e9d72cf777044e")
ALPHA = to_checksum_address("0x858c4599b25a2601b929f4b6a39b54aeb4982530")
ERC4626_VAULT = to_checksum_address("0x8edcc305e633d29bfb383872e79401c506ce9e6f")
USDC = ERC20(to_checksum_address("0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"))
PINNED_BLOCK = 26645437

FUSE = ERC4626SupplyFuse(
    ETHEREUM_ERC4626_SUPPLY_FUSE_MARKET_1, abi=ERC4626SupplyFuseAbi.MIN_ASSETS_OUT
)
MIN_ASSETS_OUT = Amount(10_000_264)
FULL_EXIT = FUSE.withdraw(
    vault_address=ERC4626_VAULT,
    amount=Amount(MAX_UINT256),
    max_shares_burned=Shares(0),
    min_assets_out=MIN_ASSETS_OUT,
)


def _simulator(rpc_eth: RpcClient) -> VaultSimulator:
    return VaultSimulator(
        rpc=rpc_eth, vault=VAULT, alpha=ALPHA, block=hex(PINNED_BLOCK)
    )


def _run(rpc_eth: RpcClient, *actions: FuseAction) -> SimulationResult:
    sim = _simulator(rpc_eth)
    sim.execute(list(actions))
    return sim.run()


def test_withdraw_matches_the_production_calldata():
    assert FULL_EXIT.data.hex() == (
        "73ed602f"
        "0000000000000000000000008edcc305e633d29bfb383872e79401c506ce9e6f"
        "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
        "0000000000000000000000000000000000000000000000000000000000000000"
        "0000000000000000000000000000000000000000000000000000000000989788"
    )


def test_simulate_withdraw_then_supply(rpc_eth: RpcClient):
    sim = _simulator(rpc_eth)
    shares = ERC20(ERC4626_VAULT)
    before = sim.observe(USDC.balance_of(VAULT))
    sim.execute([FULL_EXIT])
    withdrawn = sim.observe(USDC.balance_of(VAULT))
    shares_after_exit = sim.observe(shares.balance_of(VAULT))
    sim.execute(
        [
            FUSE.supply(
                vault_address=ERC4626_VAULT,
                amount=MIN_ASSETS_OUT,
                min_shares_out=Shares(1),
            )
        ]
    )
    supplied = sim.observe(USDC.balance_of(VAULT))
    shares_after_supply = sim.observe(shares.balance_of(VAULT))

    assert_all_success(sim.run())
    assert withdrawn.value - before.value >= MIN_ASSETS_OUT
    assert shares_after_exit.value == 0
    assert withdrawn.value - supplied.value == MIN_ASSETS_OUT
    assert shares_after_supply.value > 0


def test_simulate_each_bound_reverts_when_missed(rpc_eth: RpcClient):
    """Also proves the field order: each bound trips its own error."""
    too_many_shares = _run(
        rpc_eth,
        FUSE.withdraw(
            vault_address=ERC4626_VAULT,
            amount=Amount(MAX_UINT256),
            max_shares_burned=Shares(1),
            min_assets_out=Amount(0),
        ),
    )
    too_few_assets = _run(
        rpc_eth,
        FUSE.withdraw(
            vault_address=ERC4626_VAULT,
            amount=Amount(MAX_UINT256),
            max_shares_burned=Shares(0),
            min_assets_out=Amount(MAX_UINT256),
        ),
    )
    too_few_shares = _run(
        rpc_eth,
        FULL_EXIT,
        FUSE.supply(
            vault_address=ERC4626_VAULT,
            amount=MIN_ASSETS_OUT,
            min_shares_out=Shares(MAX_UINT256),
        ),
    )
    reasons = [
        str(result.revert_reason).split("(")[0]
        for result in (too_many_shares, too_few_assets, too_few_shares)
    ]
    assert reasons == [
        "Erc4626SupplyFuseExcessiveSharesBurned",
        "Erc4626SupplyFuseInsufficientAssets",
        "Erc4626SupplyFuseInsufficientShares",
    ]


def test_simulate_older_abis_revert_on_the_fuse(rpc_eth: RpcClient):
    legacy = ERC4626SupplyFuse(
        ETHEREUM_ERC4626_SUPPLY_FUSE_MARKET_1, abi=ERC4626SupplyFuseAbi.LEGACY
    )
    min_shares_out = ERC4626SupplyFuse(
        ETHEREUM_ERC4626_SUPPLY_FUSE_MARKET_1, abi=ERC4626SupplyFuseAbi.MIN_SHARES_OUT
    )
    exits = [
        legacy.withdraw(vault_address=ERC4626_VAULT, amount=Amount(MAX_UINT256)),
        min_shares_out.withdraw(
            vault_address=ERC4626_VAULT,
            amount=Amount(MAX_UINT256),
            max_shares_burned=Shares(0),
        ),
    ]
    assert [_run(rpc_eth, action).success for action in exits] == [False, False]
