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

from ipor_fusion import ChainId, Web3Context
from ipor_fusion.core.rpc import RpcClient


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
    rpc = RpcClient(provider_url(env_var), timeout_s=30)
    failure: str | None = None
    block = 0
    try:
        if rpc.chain_id() != 999:
            failure = "not a HyperEVM node"
        else:
            block = rpc.block_number()
            word = rpc.request(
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
            if not _l1_block_result(word):
                failure = "invalid L1 block precompile response"
    except TRANSPORT_ERRORS as exc:
        failure = type(exc).__name__
    if failure is not None:
        unavailable(
            env_var,
            f"{env_var} cannot serve L1 block precompile at {block}: {failure}",
        )
    return Web3Context(rpc, ChainId(999)).at_block(block)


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
        code = ctx.rpc.get_code(to_checksum_address(contract), block)
    except TRANSPORT_ERRORS as exc:
        failure = type(exc).__name__
    if failure is not None:
        unavailable(env_var, f"{env_var} cannot serve state at {block}: {failure}")
    if not code:
        unavailable(env_var, f"{env_var} returned no code for {contract} at {block}")
    return Web3Context(with_cache(ctx.rpc, url), ctx.chain_id).at_block(block)
