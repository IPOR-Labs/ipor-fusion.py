"""Text rendering of a vault's balance diff, from the document
`build_vault_diff_json` returns."""

from __future__ import annotations

import click

from ipor_fusion.cli.vault_rendering import _format_utc, _print_table
from ipor_fusion.substrates import format_market_label
from ipor_fusion.vault_info import (
    AmountJson,
    BalanceChangeJson,
    DiffBlockJson,
    DiffTransactionJson,
    VaultDiffJson,
)


def _print_vault_diff(document: VaultDiffJson) -> None:
    transaction = document["transaction"]
    click.echo(f"Vault:        {document['vault']}")
    click.echo(f"Chain:        {document['chain']} (chain-id={document['chain_id']})")
    if transaction is not None:
        click.echo(f"Transaction:  {transaction['hash']}")
    click.echo(f"Before:       {_format_block(document['before'])}")
    click.echo(f"After:        {_format_block(document['after'])}")
    click.echo()

    _print_changes(document)
    if transaction is not None:
        click.echo()
        _print_other_transactions(transaction)


def _format_block(block: DiffBlockJson) -> str:
    return f"end of block {block['block']} ({_format_utc(block['block_timestamp'])})"


def _print_changes(document: VaultDiffJson) -> None:
    changed = [m for m in document["markets"] if m["delta"]["raw"] != 0]
    unchanged = len(document["markets"]) - len(changed)

    click.echo(f"Balance Changes ({document['asset']['symbol']}):")
    _print_table(
        ("Balance", "Before", "After", "Change"),
        [
            *(_row(format_market_label(m["market_id"]), m) for m in changed),
            _row("Underlying on vault", document["underlying_balance_on_vault"]),
            _row("Rewards manager", document["rewards_manager_balance"]),
            _row("totalAssets", document["total_assets"]),
        ],
    )
    if unchanged:
        click.echo(f"  Markets with no change, not shown: {unchanged}")
    click.echo()
    click.echo(
        "  Market balances are the ones the vault stores: a market that was not\n"
        "  refreshed shows no change, whatever its position earned. The changes\n"
        "  need not add up to the change of totalAssets."
    )


def _row(label: str, change: BalanceChangeJson | None) -> tuple[str, ...]:
    if change is None:
        return (label, "unknown", "unknown", "unknown")
    return (
        label,
        change["before"]["formatted"],
        change["after"]["formatted"],
        _format_delta(change["delta"]),
    )


def _format_delta(delta: AmountJson) -> str:
    raw, size = delta["raw"], delta["formatted"].removeprefix("-")
    if raw == 0:
        return size
    # Six decimals are shown, so a smaller change would read as none.
    return ("+" if raw > 0 else "-") + ("<0.000001" if size == "0.0" else size)


def _print_other_transactions(transaction: DiffTransactionJson) -> None:
    others = transaction["other_transactions"]
    if not others:
        click.echo(
            "The changes cover the whole block. No other transaction with an event\n"
            "of the vault was seen in it."
        )
        return
    click.secho(
        "The changes cover the whole block, including its other transactions with\n"
        f"an event of the vault ({len(others)}):",
        fg="yellow",
    )
    for tx_hash in others:
        click.secho(f"  {tx_hash}", fg="yellow")
