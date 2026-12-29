"""A contract must not be able to make the SDK send an HTTP request.

EIP-3668 lets a contract revert with `OffchainLookup(urls, ...)`, asking the
client to fetch one of the URLs. Any address a caller passes would therefore be
a request to a URL chosen by whoever deployed the contract.
"""

from unittest.mock import patch

import pytest
import requests
from _wire import URL, answering, error, result
from eth_abi import encode
from eth_utils import to_checksum_address

from ipor_fusion import ChainId, NotPlasmaVaultError, Web3Context, parse_tx_hash
from ipor_fusion.core import rpc_codec
from ipor_fusion.core.access import resolve_access_manager
from ipor_fusion.core.rpc import RpcClient
from ipor_fusion.errors import get_revert_reason

ADDRESS = to_checksum_address("0x" + "11" * 20)
OFFCHAIN_LOOKUP_SELECTOR = bytes.fromhex("556f1830")
LOOKUP_URL = "https://192.0.2.1/lookup"
TX_HASH = parse_tx_hash("0x" + "33" * 32)


def _offchain_lookup_revert() -> str:
    args = encode(
        ["address", "string[]", "bytes", "bytes4", "bytes"],
        [ADDRESS, [LOOKUP_URL], b"", b"\xd8\xd7\x86\x9d", b""],
    )
    return "0x" + (OFFCHAIN_LOOKUP_SELECTOR + args).hex()


_TRANSACTION = {
    "blockHash": "0x" + "22" * 32,
    "blockNumber": "0x1",
    "from": ADDRESS,
    "gas": "0x5208",
    "gasPrice": "0x1",
    "hash": TX_HASH,
    "input": "0x",
    "nonce": "0x0",
    "to": ADDRESS,
    "transactionIndex": "0x0",
    "value": "0x0",
    "type": "0x0",
    "v": "0x1b",
    "r": "0x1",
    "s": "0x1",
}


def _lookup_node(request: dict[str, object]) -> object:
    """A chain where `ADDRESS` has code and reverts every call with a lookup."""
    if request["method"] == "eth_call":
        revert = {"code": 3, "message": "execution reverted"}
        return error(revert | {"data": _offchain_lookup_revert()})(request)
    answers = {"eth_getCode": "0x6000", "eth_getTransactionByHash": _TRANSACTION}
    return result(answers[str(request["method"])])(request)


@pytest.fixture
def posted_urls():
    """The URL of every HTTP request a session sends, whatever its method."""
    urls: list[str] = []
    send = requests.Session.request

    def recording(session, method, url, *args, **kwargs):
        urls.append(url)
        return send(session, method, url, *args, **kwargs)

    with (
        patch.object(requests.Session, "request", autospec=True, side_effect=recording),
        answering(_lookup_node),
    ):
        yield urls


def test_a_read_does_not_follow_a_lookup(posted_urls) -> None:
    ctx = Web3Context(RpcClient(URL), ChainId(1))

    with pytest.raises(NotPlasmaVaultError):
        resolve_access_manager(ctx, ADDRESS)

    assert set(posted_urls) == {URL}


def test_revert_replay_does_not_follow_a_lookup(posted_urls) -> None:
    receipt = rpc_codec.decode_receipt(
        {
            "transactionHash": TX_HASH,
            "blockNumber": "0x1",
            "status": "0x0",
            "logs": [],
        }
    )

    get_revert_reason(RpcClient(URL), TX_HASH, receipt)

    assert posted_urls == [URL, URL]
