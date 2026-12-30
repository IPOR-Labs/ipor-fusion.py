"""`fusion vault diff` (text and `--json`) and the MCP `vault_diff` tool pinned
byte for byte.

Only the fetches are faked: they return hand-built diffs, one of a block range
and one of a transaction. The CLI's text (`<scenario>.txt`) and `--json` output
(`<scenario>.json`) and the MCP tool's text (`<scenario>.mcp.json`) live in
`tests/fixtures/vault_diff_golden/`; regenerate them with
`UPDATE_GOLDEN=1 uv run pytest tests/test_cli_vault_diff_golden.py --no-cov`
only when an output change is intended (see `tests/_golden.py`).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from _golden import FIXTURES as GOLDEN_FIXTURES
from _golden import assert_golden, mcp_tool_text
from _vault_diff import DIFF, TX, TX_DIFF, VAULT, change
from click.testing import CliRunner

from ipor_fusion import IporFusionMarkets
from ipor_fusion.cli import config_store
from ipor_fusion.cli.config_store import FusionConfig, save_config
from ipor_fusion.cli.main import cli
from ipor_fusion.core.context import Web3Context
from ipor_fusion.mcp.models import VaultDiffResponse
from ipor_fusion.types import Decimals

FIXTURES = GOLDEN_FIXTURES / "vault_diff_golden"

# An 18-decimal asset, whose raw amounts a float could not hold, on a vault whose
# rewards manager cannot be read.
WETH_TX_DIFF = replace(
    TX_DIFF,
    diff=replace(
        DIFF,
        from_block=1_004,
        asset_symbol="WETH",
        asset_decimals=Decimals(18),
        markets={
            IporFusionMarkets.AAVE_V3: change(
                1_234_567_890_123_456_789_012, 1_200_000_000_000_000_000_001
            ),
            IporFusionMarkets.MORPHO: change(0, 34_567_890_123_456_789_011),
            IporFusionMarkets.EULER_V2: change(5 * 10**18, 5 * 10**18),
        },
        underlying_balance_on_vault=change(10**18, 10**18),
        rewards_manager_balance=None,
        total_assets=change(
            1_240_567_890_123_456_789_012, 1_240_567_890_123_456_789_012
        ),
    ),
)


@dataclass(frozen=True)
class Scenario:
    """One golden: the CLI options and the MCP tool arguments that ask for it."""

    cli_args: tuple[str, ...]
    arguments: dict[str, object]


SCENARIOS = {
    "range": Scenario(
        ("--from-block", "1000", "--to-block", "1005"),
        {"from_block": 1000, "to_block": 1005},
    ),
    "transaction": Scenario(("--tx-hash", TX), {"tx_hash": TX}),
}


@pytest.fixture(autouse=True)
def faked_fetches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A saved provider for Base, whose fetches answer with the hand-built diffs."""
    monkeypatch.setattr(config_store, "CONFIG_DIR", tmp_path / ".fusion")
    monkeypatch.setattr(config_store, "CONFIG_FILE", tmp_path / ".fusion" / "c.json")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / ".cache"))
    save_config(FusionConfig(providers={"8453": "https://rpc.example.invalid"}))
    monkeypatch.setattr(
        Web3Context, "from_url", staticmethod(lambda *_, **__: MagicMock())
    )
    with (
        patch(
            "ipor_fusion.cli.diff_cmd.fetch_vault_balance_diff",
            autospec=True,
            return_value=DIFF,
        ),
        patch(
            "ipor_fusion.cli.diff_cmd.fetch_transaction_balance_diff",
            autospec=True,
            return_value=WETH_TX_DIFF,
        ),
        patch(
            "ipor_fusion.mcp.server.fetch_vault_balance_diff",
            autospec=True,
            return_value=DIFF,
        ),
        patch(
            "ipor_fusion.mcp.server.fetch_transaction_balance_diff",
            autospec=True,
            return_value=WETH_TX_DIFF,
        ),
    ):
        yield


def _cli_output(scenario: Scenario, *options: str) -> str:
    result = CliRunner().invoke(
        cli,
        ["vault", "diff", VAULT, *scenario.cli_args, "--chain-id", "8453", *options],
    )
    assert result.exit_code == 0, result.output
    return result.stdout


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_cli_text_matches_fixture(name: str) -> None:
    assert_golden(FIXTURES / f"{name}.txt", _cli_output(SCENARIOS[name]))


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_cli_json_matches_fixture(name: str) -> None:
    assert_golden(FIXTURES / f"{name}.json", _cli_output(SCENARIOS[name], "--json"))


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_mcp_text_matches_fixture(name: str) -> None:
    text = mcp_tool_text(
        "vault_diff",
        {"vault_address": VAULT, "chain_id": 8453, **SCENARIOS[name].arguments},
        VaultDiffResponse,
    )

    assert_golden(FIXTURES / f"{name}.mcp.json", text)
    cli_document = json.loads((FIXTURES / f"{name}.json").read_text("utf-8"))
    assert json.loads(text) == cli_document
