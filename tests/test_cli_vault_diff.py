"""`fusion vault diff` over faked fetches: its arguments, output and errors."""

from __future__ import annotations

import json
from collections.abc import Iterator
from unittest.mock import ANY, MagicMock, patch

import pytest
from _vault_diff import DIFF, TX, TX_DIFF, VAULT
from click.testing import CliRunner, Result

from ipor_fusion import (
    ContractNotFoundError,
    NotPlasmaVaultError,
    build_vault_diff_json,
)
from ipor_fusion.cli.main import cli
from ipor_fusion.types import ChainId

CTX = MagicMock()


@pytest.fixture(autouse=True)
def build_ctx() -> Iterator[MagicMock]:
    with (
        patch("ipor_fusion.cli.diff_cmd.load_config", autospec=True),
        patch(
            "ipor_fusion.cli.diff_cmd._build_ctx",
            autospec=True,
            return_value=(ChainId(8453), CTX),
        ) as build,
    ):
        yield build


@pytest.fixture(autouse=True)
def fetch_range() -> Iterator[MagicMock]:
    with patch(
        "ipor_fusion.cli.diff_cmd.fetch_vault_balance_diff",
        autospec=True,
        return_value=DIFF,
    ) as fetch:
        yield fetch


@pytest.fixture(autouse=True)
def fetch_tx() -> Iterator[MagicMock]:
    with patch(
        "ipor_fusion.cli.diff_cmd.fetch_transaction_balance_diff",
        autospec=True,
        return_value=TX_DIFF,
    ) as fetch:
        yield fetch


def _run(*args: str) -> Result:
    return CliRunner().invoke(cli, ["vault", "diff", VAULT, *args])


def test_a_block_range(fetch_range: MagicMock, fetch_tx: MagicMock) -> None:
    result = _run("--from-block", "1000", "--to-block", "1005", "--json")

    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == build_vault_diff_json(DIFF, "base")
    fetch_range.assert_called_once_with(
        CTX, vault=VAULT, from_block=1000, to_block=1005
    )
    fetch_tx.assert_not_called()


def test_a_transaction(fetch_range: MagicMock, fetch_tx: MagicMock) -> None:
    result = _run("--tx-hash", TX.upper().replace("0X", "0x"), "--json")

    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == build_vault_diff_json(TX_DIFF, "base")
    fetch_tx.assert_called_once_with(CTX, vault=VAULT, tx_hash=TX)
    fetch_range.assert_not_called()


def test_the_vault_and_the_chain_choose_the_provider(build_ctx: MagicMock) -> None:
    result = _run("--tx-hash", TX, "--chain-id", "base")

    assert result.exit_code == 0, result.output
    build_ctx.assert_called_once_with(ANY, VAULT, ChainId(8453), None)


def test_text_is_the_default() -> None:
    result = _run("--tx-hash", TX)

    assert result.exit_code == 0, result.output
    assert f"Transaction:  {TX}" in result.output
    assert "Balance Changes (USDC):" in result.output


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--from-block", "1000"],
        ["--to-block", "1005"],
        # 0 reads as an omitted block.
        ["--from-block", "0", "--to-block", "1005"],
        ["--from-block", "1000", "--to-block", "0"],
        ["--from-block", "0", "--to-block", "0"],
        ["--tx-hash", TX, "--from-block", "1000"],
        ["--tx-hash", TX, "--to-block", "1005"],
        ["--tx-hash", TX, "--from-block", "1000", "--to-block", "1005"],
    ],
)
def test_any_other_combination_is_a_usage_error(
    args: list[str], build_ctx: MagicMock
) -> None:
    result = _run(*args)

    assert result.exit_code == 2
    assert "Pass either --tx-hash, or both" in result.output
    build_ctx.assert_not_called()


@pytest.mark.parametrize("to_block", ["1000", "999"])
def test_a_range_has_to_go_forward(to_block: str, build_ctx: MagicMock) -> None:
    result = _run("--from-block", "1000", "--to-block", to_block)

    assert result.exit_code == 2
    assert "--from-block must be lower than --to-block" in result.output
    build_ctx.assert_not_called()


@pytest.mark.parametrize("tx_hash", ["", "0x1234", TX[2:]])
def test_a_malformed_hash_is_a_usage_error(tx_hash: str, build_ctx: MagicMock) -> None:
    result = _run("--tx-hash", tx_hash)

    assert result.exit_code == 2
    assert "invalid transaction hash" in result.output
    build_ctx.assert_not_called()


@pytest.mark.parametrize("error", [ContractNotFoundError, NotPlasmaVaultError])
def test_not_a_vault_is_a_usage_error(
    error: type[Exception], fetch_tx: MagicMock
) -> None:
    fetch_tx.side_effect = error("nothing to diff here")

    result = _run("--tx-hash", TX)

    assert result.exit_code == 2
    assert "nothing to diff here" in result.output
