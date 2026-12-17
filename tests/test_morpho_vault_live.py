"""`read_morpho_vault` against Ethereum and Base at a finalized block: what
the vault reports itself must agree with what the reader assembled from it.

Each chain is skipped without its provider (``ETHEREUM_PROVIDER_URL``,
``BASE_PROVIDER_URL``; failed when the run requires it, see `_live`).
Checked, for a MetaMorpho V1 and a Vault V2 with each kind of adapter:

- every allocator and sentinel listed is one the vault confirms;
- a V1's markets are those of its withdraw queue, in that order, and its
  supply in them, interest included, sums to the totalAssets() it reports;
- a V2 cap's id is the hash of its id data, and its adapters hold no more
  than the vault's total assets and are of the kind expected;
- liquidity never exceeds the vault's total assets, nor what its liquidity
  adapter holds on top of the idle assets.
"""

from __future__ import annotations

from functools import cache

import pytest
from _live import provider_url
from _rpc_cache import http_provider
from eth_utils import keccak
from web3 import Web3

from ipor_fusion import Web3Context, read_morpho_vault
from ipor_fusion.morpho_api import VaultV1Info, VaultV2Info
from ipor_fusion.readers.morpho_vault_contracts import MorphoVaultContract

ETHEREUM = ("ETHEREUM_PROVIDER_URL", 1)
BASE = ("BASE_PROVIDER_URL", 8453)

V1_VAULTS = [
    pytest.param(
        ETHEREUM, "0xBEEF01735c132Ada46AA9aA4c54623cAA92A64CB", id="eth-steak-usdc"
    ),
    pytest.param(
        BASE,
        "0xeE8F4eC5672F09119b96Ab6fB59C27E1b7e44b61",
        id="base-gauntlet-usdc-prime",
    ),
]
V2_VAULTS = [
    pytest.param(
        ETHEREUM,
        "0xB885F6d448dA7E2C642Ec31190B629E40E87B069",
        "MorphoMarketV1",
        id="eth-yearn-og-usdc",
    ),
    pytest.param(
        ETHEREUM,
        "0x029ffaec0A46e72eB1d2b7Cb126505739f7Cf02e",
        "MorphoVaultV2",
        id="eth-nested-v2",
    ),
    pytest.param(
        BASE,
        "0xbeeff2490FEffa212faC2f6553682C219E6a8845",
        "MorphoMarketV1",
        id="base-steakhouse-high-yield-usdc",
    ),
    pytest.param(
        BASE,
        "0x2Ba14b2e1E7D2189D3550b708DFCA01f899f33c1",
        "MetaMorpho",
        id="base-ousd-v2",
    ),
    pytest.param(
        BASE,
        "0x189A1a23F46321a196646314E6a078a404513C8F",
        "MorphoVaultV2",
        id="base-splits-earn-usdc",
    ),
]


@cache
def _ctx(chain: tuple[str, int]) -> Web3Context:
    env, chain_id = chain
    w3 = Web3(http_provider(provider_url(env)))
    w3.middleware_onion.remove("validation")
    finalized = w3.eth.get_block("finalized")["number"]
    return Web3Context(w3, chain_id).at_block(finalized)


def _confirms(ctx: Web3Context, vault: str, getter: str, account: str) -> bool:
    return (
        MorphoVaultContract(Web3.to_checksum_address(vault))
        .has_role(getter, Web3.to_checksum_address(account))
        .call(ctx)
    )


@pytest.mark.parametrize(("chain", "address"), V1_VAULTS)
def test_a_metamorpho_v1_matches_what_it_reports(
    chain: tuple[str, int], address: str
) -> None:
    ctx = _ctx(chain)
    vault_address = Web3.to_checksum_address(address)
    info = read_morpho_vault(ctx, vault_address)

    assert isinstance(info, VaultV1Info)
    vault = MorphoVaultContract(vault_address)
    queue = [
        vault.withdraw_queue(i).call(ctx)
        for i in range(vault.uint("withdrawQueueLength").call(ctx))
    ]
    assert [a.market_id for a in info.allocations] == queue
    assert info.allocators
    assert all(_confirms(ctx, address, "isAllocator", a) for a in info.allocators)
    for allocation in info.allocations:
        assert allocation.supply_assets <= allocation.market_supply_assets
    assert sum(a.supply_assets for a in info.allocations) == info.total_assets


@pytest.mark.parametrize(("chain", "address", "adapter_type"), V2_VAULTS)
def test_a_vault_v2_matches_what_it_reports(
    chain: tuple[str, int], address: str, adapter_type: str
) -> None:
    ctx = _ctx(chain)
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
    assert adapter_type in {a.adapter_type for a in info.adapters}
    assert all(a.adapter_type != "Unknown" for a in info.adapters)
