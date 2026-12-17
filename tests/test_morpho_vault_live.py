"""`read_morpho_vault` against Ethereum at a finalized block: what the vault
reports itself must agree with what the reader assembled from it.

Skipped without ``ETHEREUM_PROVIDER_URL`` (failed when the run requires it,
see `_live`). Checked, for MetaMorpho V1 and two Vault V2:

- every allocator and sentinel listed is one the vault confirms;
- a V1's markets are those of its withdraw queue, in that order, and its
  supply in them, interest included, sums to the totalAssets() it reports;
- a V2 cap's id is the hash of its id data, and its adapters hold no more
  than the vault's total assets;
- liquidity never exceeds the vault's total assets, nor what its liquidity
  adapter holds on top of the idle assets.
"""

from __future__ import annotations

import pytest
from _live import provider_url
from _rpc_cache import http_provider
from eth_utils import keccak
from web3 import Web3

from ipor_fusion import Web3Context, read_morpho_vault
from ipor_fusion.morpho_api import VaultV1Info, VaultV2Info
from ipor_fusion.readers.morpho_vault_contracts import MorphoVaultContract

STEAK_USDC = Web3.to_checksum_address("0xBEEF01735c132Ada46AA9aA4c54623cAA92A64CB")
YEARN_OG_USDC_V2 = Web3.to_checksum_address(
    "0xB885F6d448dA7E2C642Ec31190B629E40E87B069"
)
# Its one adapter deposits into another Vault V2.
NESTED_V2 = Web3.to_checksum_address("0x029ffaec0A46e72eB1d2b7Cb126505739f7Cf02e")


@pytest.fixture(scope="module")
def ctx() -> Web3Context:
    w3 = Web3(http_provider(provider_url("ETHEREUM_PROVIDER_URL")))
    w3.middleware_onion.remove("validation")
    finalized = w3.eth.get_block("finalized")["number"]
    return Web3Context(w3, 1).at_block(finalized)


def _confirms(ctx: Web3Context, vault: str, getter: str, account: str) -> bool:
    return (
        MorphoVaultContract(Web3.to_checksum_address(vault))
        .has_role(getter, Web3.to_checksum_address(account))
        .call(ctx)
    )


def test_a_metamorpho_v1_matches_what_it_reports(ctx: Web3Context) -> None:
    info = read_morpho_vault(ctx, STEAK_USDC)

    assert isinstance(info, VaultV1Info)
    vault = MorphoVaultContract(STEAK_USDC)
    queue = [
        vault.withdraw_queue(i).call(ctx)
        for i in range(vault.uint("withdrawQueueLength").call(ctx))
    ]
    assert [a.market_id for a in info.allocations] == queue
    assert info.allocators
    assert all(_confirms(ctx, STEAK_USDC, "isAllocator", a) for a in info.allocators)
    for allocation in info.allocations:
        assert allocation.supply_assets <= allocation.market_supply_assets
    assert sum(a.supply_assets for a in info.allocations) == info.total_assets


@pytest.mark.parametrize("address", [YEARN_OG_USDC_V2, NESTED_V2])
def test_a_vault_v2_matches_what_it_reports(ctx: Web3Context, address: str) -> None:
    info = read_morpho_vault(ctx, Web3.to_checksum_address(address))

    assert isinstance(info, VaultV2Info)
    assert info.caps
    for cap in info.caps:
        assert "0x" + keccak(bytes.fromhex(cap.id_data[2:])).hex() == cap.cap_id
    assert all(_confirms(ctx, address, "isAllocator", a) for a in info.allocators)
    assert all(_confirms(ctx, address, "isSentinel", a) for a in info.sentinels)
    assert sum(a.assets for a in info.adapters) <= info.total_assets
    assert info.idle_assets <= info.liquidity <= info.total_assets
    held = info.liquidity_adapter.assets if info.liquidity_adapter else 0
    assert info.liquidity - info.idle_assets <= held
    assert all(a.adapter_type != "Unknown" for a in info.adapters)
