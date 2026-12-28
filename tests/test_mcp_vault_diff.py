"""The vault_diff MCP tool over faked fetches."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest
from _vault_diff import DIFF, TX, TX_DIFF, VAULT
from mcp.server.fastmcp.exceptions import ToolError

from ipor_fusion import build_vault_diff_json
from ipor_fusion.cli.config_store import FusionConfig
from ipor_fusion.mcp import server

CTX = MagicMock()


@pytest.fixture(autouse=True)
def build_ctx() -> Iterator[MagicMock]:
    config = FusionConfig(providers={"8453": "https://rpc.example.com"})
    with (
        patch.object(server, "load_config", autospec=True, return_value=config),
        patch.object(
            server, "_build_ctx", autospec=True, return_value=(CTX, None)
        ) as build,
    ):
        yield build


@pytest.fixture(autouse=True)
def fetch_range() -> Iterator[MagicMock]:
    with patch.object(
        server, "fetch_vault_balance_diff", autospec=True, return_value=DIFF
    ) as fetch:
        yield fetch


@pytest.fixture(autouse=True)
def fetch_tx() -> Iterator[MagicMock]:
    with patch.object(
        server, "fetch_transaction_balance_diff", autospec=True, return_value=TX_DIFF
    ) as fetch:
        yield fetch


def _call(**arguments: object) -> dict[str, object]:
    _content, structured = asyncio.run(
        server.mcp.call_tool("vault_diff", {"vault_address": VAULT, **arguments})
    )
    assert isinstance(structured, dict)
    return structured


@pytest.mark.parametrize("filler", [{}, {"tx_hash": ""}])
def test_a_block_range(
    filler: dict[str, object], fetch_range: MagicMock, fetch_tx: MagicMock
) -> None:
    result = _call(from_block=1000, to_block=1005, **filler)

    assert result == build_vault_diff_json(DIFF, "base")
    fetch_range.assert_called_once_with(
        CTX, vault=VAULT, from_block=1000, to_block=1005
    )
    fetch_tx.assert_not_called()


def test_a_transaction_with_the_blocks_filled_with_zeros(
    fetch_range: MagicMock, fetch_tx: MagicMock
) -> None:
    result = _call(tx_hash=TX, from_block=0, to_block=0)

    assert result == build_vault_diff_json(TX_DIFF, "base")
    fetch_tx.assert_called_once_with(CTX, vault=VAULT, tx_hash=TX)
    fetch_range.assert_not_called()


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"from_block": 1000},
        {"to_block": 1005},
        {"from_block": 0, "to_block": 1005},
        {"from_block": 1000, "to_block": 0},
        {"from_block": 0, "to_block": 0},
        {"tx_hash": TX, "from_block": 1000},
        {"tx_hash": TX, "to_block": 1005},
        {"tx_hash": TX, "from_block": 1000, "to_block": 1005},
    ],
)
def test_any_other_combination_is_refused(
    arguments: dict[str, object], build_ctx: MagicMock
) -> None:
    with pytest.raises(ToolError, match="Pass either tx_hash, or both"):
        _call(**arguments)
    build_ctx.assert_not_called()


@pytest.mark.parametrize("to_block", [1000, 999])
def test_a_range_has_to_go_forward(to_block: int, build_ctx: MagicMock) -> None:
    with pytest.raises(ToolError, match="from_block must be lower than to_block"):
        _call(from_block=1000, to_block=to_block)
    build_ctx.assert_not_called()


def test_an_unsupported_chain_fails_before_rpc(build_ctx: MagicMock) -> None:
    with pytest.raises(ToolError, match=r"chain 10 \(optimism\)"):
        _call(tx_hash=TX, chain_id=10)
    build_ctx.assert_not_called()
