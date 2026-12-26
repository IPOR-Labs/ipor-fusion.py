"""Gates of the tests that need a live provider or network source.

Locally a missing or unreachable source skips the test. A run that names the
source in ``IPOR_FUSION_REQUIRE_LIVE`` (comma-separated: provider env var names
such as ``BASE_PROVIDER_URL``, or ``GITHUB`` for the Solidity mirrors) fails
instead, so a green CI run means the live checks ran rather than skipped.
Messages carry the exception type only: provider URLs embed API keys.
"""

from __future__ import annotations

import os
from typing import NoReturn

import pytest
from _rpc_cache import TRANSPORT_ERRORS, with_cache
from eth_utils import to_checksum_address
from web3 import Web3

from ipor_fusion import Web3Context


def required() -> frozenset[str]:
    return frozenset(
        name.strip()
        for name in os.environ.get("IPOR_FUSION_REQUIRE_LIVE", "").split(",")
        if name.strip()
    )


def unavailable(source: str, reason: str) -> NoReturn:
    """Skip, or fail when this run requires ``source``."""
    if source in required():
        pytest.fail(f"{source} is required in this run: {reason}", pytrace=False)
    pytest.skip(reason)


def provider_url(env_var: str) -> str:
    url = os.environ.get(env_var)
    if not url:
        unavailable(env_var, f"{env_var} not set")
    return url


def hypercore_context(env_var: str) -> Web3Context:
    """Pin the head and independently probe Core state there, without caching."""
    w3 = Web3(Web3.HTTPProvider(provider_url(env_var), request_kwargs={"timeout": 30}))
    failure: str | None = None
    block = 0
    try:
        if w3.eth.chain_id != 999:
            failure = "not a HyperEVM node"
        else:
            block = w3.eth.block_number
            response = w3.provider.make_request(
                "eth_call",
                [
                    {
                        "to": "0x0000000000000000000000000000000000000809",
                        "data": "0x",
                        "gas": hex(121_000),
                    },
                    hex(block),
                ],
            )
            if "error" in response or not _l1_block_result(response.get("result")):
                failure = "invalid L1 block precompile response"
    except TRANSPORT_ERRORS as exc:
        failure = type(exc).__name__
    if failure is not None:
        unavailable(
            env_var,
            f"{env_var} cannot serve L1 block precompile at {block}: {failure}",
        )
    return Web3Context(w3, 999).at_block(block)


def _l1_block_result(result: object) -> bool:
    if not isinstance(result, str) or len(result) != 66 or not result.startswith("0x"):
        return False
    try:
        raw = bytes.fromhex(result[2:])
    except ValueError:
        return False
    return len(raw) == 32 and 0 < int.from_bytes(raw, "big") < 2**64


def archive_context(env_var: str, block: int, contract: str) -> Web3Context:
    """A context pinned to ``block`` on the provider in ``env_var``, once it
    has connected and served ``contract``'s code at that block (historical
    state, not just the header); later SDK errors are test failures, not
    infrastructure. Its reads at finalized blocks go through `_rpc_cache`; the
    probe always reaches the node, since a cached answer would vouch for a
    provider that can no longer serve the block."""
    url = provider_url(env_var)
    # The failure is reported outside the except block: a chained traceback
    # would print the request URL, which embeds the API key.
    failure: str | None = None
    try:
        ctx = Web3Context.from_url(url)
        code = ctx.web3.eth.get_code(to_checksum_address(contract), block)
    except TRANSPORT_ERRORS as exc:
        failure = type(exc).__name__
    if failure is not None:
        unavailable(env_var, f"{env_var} cannot serve state at {block}: {failure}")
    if not code:
        unavailable(env_var, f"{env_var} returned no code for {contract} at {block}")
    # `from_url`'s middleware lives on the `Web3`, so swapping the provider keeps it.
    ctx.web3.provider = with_cache(ctx.web3.provider)
    return ctx.at_block(block)
