"""Offline witnesses through the registered MCP tool boundary.

Explicit exception handling keeps mutant kills attributable to AssertionError;
pytest.raises would instead raise pytest's Failed when an exception is missing.
"""

import asyncio

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from ipor_fusion.cli.config_store import FusionConfig
from ipor_fusion.mcp import server


def test_tool_failure_redacts_provider_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(since: str | None = None) -> None:
        raise ValueError("request failed: https://rpc.example.com/fixture-secret")

    monkeypatch.setattr(server, "read_changelog", fail)
    message = ""
    try:
        asyncio.run(server.mcp.call_tool("server_info", {}))
    except ToolError as exc:
        message = str(exc)
    assert message and "fixture-secret" not in message


def test_chain_zero_is_refused_before_config_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    writes: list[FusionConfig] = []
    monkeypatch.setattr(server, "load_config", lambda: FusionConfig())
    monkeypatch.setattr(server, "save_config", writes.append)
    refused = False
    try:
        asyncio.run(
            server.mcp.call_tool(
                "config_set_provider", {"url": "https://rpc.example.com", "chain_id": 0}
            )
        )
    except ToolError:
        refused = True
    assert refused and not writes


def test_block_zero_reaches_tool_as_latest(monkeypatch: pytest.MonkeyPatch) -> None:
    blocks: list[int | None] = []

    def build(
        cfg: FusionConfig, chain_id: int, block_number: int | None = None
    ) -> None:
        blocks.append(block_number)
        raise ValueError("fixture stops before RPC")

    monkeypatch.setattr(server, "load_config", lambda: FusionConfig())
    monkeypatch.setattr(server, "_build_ctx", build)
    try:
        asyncio.run(
            server.mcp.call_tool(
                "vault_info",
                {
                    "vault_address": "0x1111111111111111111111111111111111111111",
                    "chain_id": 1,
                    "block_number": 0,
                },
            )
        )
    except ToolError:
        pass
    assert blocks == [None]
