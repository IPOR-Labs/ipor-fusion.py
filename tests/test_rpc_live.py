"""`RpcClient` against web3 on live nodes: the same reads at one finalized
block, so that the generated answers of `test_rpc_differential.py` are not the
only evidence of what nodes send."""

from __future__ import annotations

import pytest
import requests
from _live import provider_url, unavailable
from eth_typing import ChecksumAddress
from eth_utils import to_checksum_address
from test_rpc_differential import plain
from web3 import Web3
from web3.exceptions import ContractLogicError

from ipor_fusion import BlockNotFoundError, ContractRevertError, parse_tx_hash
from ipor_fusion.core.rpc import RpcClient

TOTAL_SUPPLY = bytes.fromhex("18160ddd")
NO_SUCH_FUNCTION = bytes.fromhex("deadbeef")
#: Each chain's USDC.
CONTRACTS = {
    "ETHEREUM_PROVIDER_URL": "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
    "BASE_PROVIDER_URL": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
    "ARBITRUM_PROVIDER_URL": "0xaf88d065e77c8cC2239327C5EDb3A432268e5831",
}


@pytest.mark.parametrize("env_var", sorted(CONTRACTS))
def test_live_reads_match_web3(env_var: str):
    url = provider_url(env_var)
    # Reported outside the except block: a chained traceback would print the
    # request URL, which embeds the API key.
    failure: str | None = None
    try:
        _compare_reads(url, to_checksum_address(CONTRACTS[env_var]))
    except requests.RequestException as exc:
        failure = type(exc).__name__
    if failure is not None:
        unavailable(env_var, f"{env_var} did not answer: {failure}")


def _compare_reads(url: str, token: ChecksumAddress) -> None:
    old, new = Web3(Web3.HTTPProvider(url)), RpcClient(url)
    old.provider.global_ccip_read_enabled = False
    assert new.chain_id() == old.eth.chain_id
    block = new.get_block("finalized")
    number, block_hash = block["number"], block["hash"]
    assert block == plain(old.eth.get_block(number))
    assert block == new.get_block(block_hash)

    assert new.get_code(token, number) == old.eth.get_code(token, number)
    assert new.get_storage_at(token, 1, number) == old.eth.get_storage_at(
        token, 1, number
    )
    assert new.get_transaction_count(token, number) == old.eth.get_transaction_count(
        token, number
    )
    supply = new.call({"to": token, "data": TOTAL_SUPPLY}, number)
    assert supply == old.eth.call({"to": token, "data": TOTAL_SUPPLY}, number)
    assert int.from_bytes(supply, "big") > 0

    logs = new.get_logs({"address": [token], "fromBlock": number, "toBlock": number})
    assert logs == plain(
        old.eth.get_logs({"address": token, "fromBlock": number, "toBlock": number})
    )
    transactions = block["transactions"]
    for tx_hash in transactions[:1] + transactions[-1:]:
        receipt = new.get_transaction_receipt(parse_tx_hash(tx_hash.to_0x_hex()))
        assert receipt == plain(old.eth.get_transaction_receipt(tx_hash))
        ours = plain(new.get_transaction(parse_tx_hash(tx_hash.to_0x_hex())))
        theirs = plain(old.eth.get_transaction(tx_hash))
        assert isinstance(ours, dict)
        assert isinstance(theirs, dict)
        # Left as the node sent them: the SDK reads neither.
        for raw in ("accessList", "authorizationList", "blobVersionedHashes"):
            ours.pop(raw, None)
            theirs.pop(raw, None)
        assert ours == theirs

    with pytest.raises(ContractRevertError):
        new.call({"to": token, "data": NO_SUCH_FUNCTION}, number)
    with pytest.raises(ContractLogicError):
        old.eth.call({"to": token, "data": NO_SUCH_FUNCTION}, number)
    with pytest.raises(BlockNotFoundError):
        new.get_block(number + 10**9)
