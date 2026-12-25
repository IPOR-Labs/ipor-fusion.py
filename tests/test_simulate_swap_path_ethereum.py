"""A swap through two pools on the deployed Ethereum `UniswapV3SwapFuse`.

Replays USDC -> WETH -> POL of transaction
0xb8c3593bf821c3a10f13973fad286c5c982d3b9da04792860c12e44a23f45c5f one block
before it was mined, sent by the vault's own alpha. The vault claimed the USDC in
the same batch, so the simulation puts it there with a balance override.
"""

from _simulate import assert_all_success
from web3 import Web3

from ipor_fusion import (
    ERC20,
    UniswapV3SwapFuse,
    VaultSimulator,
    erc20_balance_slot,
)

BLOCK = 25671474
VAULT = Web3.to_checksum_address("0x5f304564bd957a28c4a4472ded30c91ffeb05fb4")
ALPHA = Web3.to_checksum_address("0xc67e243d4e63bfbebed81b18380d70530a66a323")
SWAP_FUSE = Web3.to_checksum_address("0xa1d8600f64aa82161ba9265ffebfde6a78f1275c")
USDC = Web3.to_checksum_address("0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48")
WETH = Web3.to_checksum_address("0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2")
POL = Web3.to_checksum_address("0x455e53cbb86018ac2b8092fdcd39d8444affc3f6")
AMOUNT_IN = 1_248549
MIN_AMOUNT_OUT = 17_082911391387288445


def test_simulate_swap_path_through_two_pools(web3_eth):
    slot = erc20_balance_slot(web3_eth, USDC, block=BLOCK)
    sim = VaultSimulator(web3=web3_eth, vault=VAULT, alpha=ALPHA, block=hex(BLOCK))
    sim.with_erc20_balance(USDC, VAULT, AMOUNT_IN, slot=slot)
    tokens = (ERC20(USDC), ERC20(WETH), ERC20(POL))

    before = [sim.observe(token.balance_of(VAULT)) for token in tokens]
    swap = UniswapV3SwapFuse(SWAP_FUSE).swap_path(
        tokens=[USDC, WETH, POL],
        fees=[500, 3000],
        amount_in=AMOUNT_IN,
        min_amount_out=MIN_AMOUNT_OUT,
    )
    sim.execute([swap])
    after = [sim.observe(token.balance_of(VAULT)) for token in tokens]
    assert_all_success(sim.run())

    usdc, weth, pol = (a.value - b.value for b, a in zip(before, after, strict=True))
    assert usdc == -AMOUNT_IN
    assert weth == 0
    assert pol >= MIN_AMOUNT_OUT
