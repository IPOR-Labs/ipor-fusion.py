"""Read-only identity checks for the official HyperEVM market-55 contracts."""

import json
from pathlib import Path

import pytest
from _live import archive_context
from eth_utils import keccak, to_checksum_address

from ipor_fusion.core.context import Web3Context
from ipor_fusion.readers.hypercore import HYPERCORE_PENDING_READERS

OFFICIAL = json.loads(
    (Path(__file__).parent / "fixtures" / "hypercore_official.json").read_text()
)
CONTRACTS: dict[str, str] = OFFICIAL["contracts"]
PINNED_BLOCK = 52_624_291  # HyperEVM, 2026-11-30: every contract is deployed


def test_default_pending_reader_is_the_published_one() -> None:
    expected = CONTRACTS["HyperCorePendingReader"]
    assert HYPERCORE_PENDING_READERS[OFFICIAL["chain_id"]] == expected


@pytest.fixture(scope="module")
def ctx() -> Web3Context:
    pinned = archive_context(
        "HYPEREVM_PROVIDER_URL", PINNED_BLOCK, CONTRACTS["HyperCoreBalanceFuse"]
    )
    assert pinned.chain_id == OFFICIAL["chain_id"]
    return pinned


def _read(ctx: Web3Context, address: str, signature: str) -> bytes:
    return ctx.web3.eth.call(
        {"to": address, "data": keccak(text=signature)[:4]},
        block_identifier=PINNED_BLOCK,
    )


@pytest.mark.parametrize("name", list(CONTRACTS))
def test_official_contract_identity(ctx: Web3Context, name: str) -> None:
    address = to_checksum_address(CONTRACTS[name])
    assert ctx.web3.eth.get_code(address, block_identifier=PINNED_BLOCK)
    # the pre-hooks and the reader have neither getter
    if not name.endswith("Fuse"):
        return
    assert int.from_bytes(_read(ctx, address, "MARKET_ID()")) == 55
    version = _read(ctx, address, "VERSION()")
    assert to_checksum_address(version[-20:]) == address
