"""A provider saved under one chain that serves another is refused: its answers
would be read as the configured chain's."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from _fake_rpc import FakeRpc
from click.testing import CliRunner

from ipor_fusion import NullCache, Web3Context
from ipor_fusion.cli import config_store
from ipor_fusion.cli.config_store import FusionConfig, save_config
from ipor_fusion.cli.main import cli
from ipor_fusion.mcp.server import vault_info, vault_validate
from ipor_fusion.types import ChainId

VAULT = "0x" + "11" * 20


@pytest.fixture
def base_node_saved_as_ethereum(tmp_path, monkeypatch):
    monkeypatch.setattr(config_store, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config_store, "CONFIG_FILE", tmp_path / "config.json")
    save_config(FusionConfig(providers={"1": "https://rpc.example.com"}))

    def handler(to: str, data: bytes) -> bytes:
        raise AssertionError("nothing is read from a provider of another chain")

    node = FakeRpc(chain_id=8453, block=1, timestamp=1, handler=handler)
    ctx = Web3Context(node, ChainId(8453), cache=NullCache())
    with patch.object(Web3Context, "from_url", return_value=ctx):
        yield


@pytest.mark.parametrize(
    "command",
    [
        ["vault", "info", VAULT, "--chain-id", "1"],
        ["vault", "validate", VAULT, "--chain-id", "1"],
        ["vault", "add", VAULT, "--chain-id", "1"],
        ["market", "morpho-blue", "0x" + "ab" * 32, "--chain", "1"],
        ["market", "meta-morpho", VAULT, "--chain", "1"],
        ["fuse", "whitelist", "--market-id", "14", "--chain", "1"],
    ],
)
def test_cli_refuses(base_node_saved_as_ethereum, command):
    result = CliRunner().invoke(cli, command)

    assert result.exit_code != 0
    assert "serves chain 8453, not chain 1" in result.output


@pytest.mark.parametrize("tool", [vault_info, vault_validate])
def test_mcp_refuses(base_node_saved_as_ethereum, tool):
    with pytest.raises(ValueError, match="serves chain 8453, not chain 1"):
        tool(VAULT, chain_id=ChainId(1))
