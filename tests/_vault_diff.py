"""A hand-built `VaultBalanceDiff` and `TransactionBalanceDiff` for tests of what
is made from one. A test that needs other numbers takes them with
`dataclasses.replace`."""

from __future__ import annotations

from eth_utils import to_checksum_address

from ipor_fusion import (
    BalanceChange,
    IporFusionMarkets,
    TransactionBalanceDiff,
    VaultBalanceDiff,
)
from ipor_fusion.types import (
    Amount,
    ChainId,
    Decimals,
    Timestamp,
    parse_plasma_vault_address,
    parse_tx_hash,
)

VAULT = parse_plasma_vault_address(to_checksum_address("0x" + "7a" * 20))
ASSET = to_checksum_address("0x" + "5d" * 20)
TX, OTHER = (parse_tx_hash(bytes([n]) * 32) for n in (0xAA, 0xEE))


def change(before: int, after: int) -> BalanceChange:
    return BalanceChange(Amount(before), Amount(after))


DIFF = VaultBalanceDiff(
    vault=VAULT,
    chain_id=ChainId(8453),
    from_block=1_000,
    to_block=1_005,
    from_block_timestamp=Timestamp(1_700_000_000),
    to_block_timestamp=Timestamp(1_700_000_010),
    asset=ASSET,
    asset_symbol="USDC",
    asset_decimals=Decimals(6),
    markets={
        IporFusionMarkets.MORPHO: change(0, 2_500_000),
        IporFusionMarkets.AAVE_V3: change(7_000_000, 7_000_000),
    },
    underlying_balance_on_vault=change(4_000_000, 1_500_000),
    rewards_manager_balance=change(300_000, 100_000),
    total_assets=change(11_000_000, 11_000_000),
)
TX_DIFF = TransactionBalanceDiff(tx_hash=TX, diff=DIFF, other_transactions=(OTHER,))
