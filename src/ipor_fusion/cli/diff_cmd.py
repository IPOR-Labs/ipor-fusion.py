"""`fusion vault diff`: what a transaction or a block range changed in a vault's
balances."""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import partial

import click

from ipor_fusion.chains import CHAIN_NAMES
from ipor_fusion.cli.config_store import load_config
from ipor_fusion.cli.options import (
    BLOCK_NUMBER,
    CHAIN,
    VAULT_ADDRESS,
    _build_ctx,
)
from ipor_fusion.cli.vault_diff_view import _print_vault_diff
from ipor_fusion.core.context import Web3Context
from ipor_fusion.errors import ContractNotFoundError, NotPlasmaVaultError
from ipor_fusion.types import ChainId, PlasmaVaultAddress, TxHash, parse_tx_hash
from ipor_fusion.vault_diff import (
    TransactionBalanceDiff,
    VaultBalanceDiff,
    fetch_transaction_balance_diff,
    fetch_vault_balance_diff,
)
from ipor_fusion.vault_info import build_vault_diff_json


def _parse_tx_hash(tx_hash: str) -> TxHash:
    try:
        return parse_tx_hash(tx_hash)
    except ValueError as exc:
        raise click.BadParameter(str(exc), param_hint="--tx-hash") from exc


@click.command("diff")
@click.argument("vault_address", type=VAULT_ADDRESS)
@click.option(
    "--tx-hash", default=None, help="Diff the block of this transaction (0x...)."
)
@click.option(
    "--from-block",
    type=BLOCK_NUMBER,
    default=None,
    help="Diff from the end of this block; needs --to-block. 0 reads as omitted.",
)
@click.option(
    "--to-block",
    type=BLOCK_NUMBER,
    default=None,
    help="Diff to the end of this block; needs --from-block. 0 reads as omitted.",
)
@click.option(
    "--chain-id", type=CHAIN, default=None, help="Chain ID or name (e.g. 1, ethereum)."
)
@click.option(
    "--json", "json_output", is_flag=True, default=False, help="Output as JSON."
)
def diff(
    vault_address: PlasmaVaultAddress,
    tx_hash: str | None,
    from_block: int | None,
    to_block: int | None,
    chain_id: ChainId | None,
    json_output: bool,
) -> None:
    """Show how a vault's balances changed, per market, over the block of one
    transaction or over a block range.

    Pass either --tx-hash, or both --from-block and --to-block. Blocks that are
    not recent require an archive node.
    """
    fetch: Callable[[Web3Context], VaultBalanceDiff | TransactionBalanceDiff]
    if tx_hash is not None and from_block is None and to_block is None:
        fetch = partial(
            fetch_transaction_balance_diff,
            vault=vault_address,
            tx_hash=_parse_tx_hash(tx_hash),
        )
    elif tx_hash is None and from_block is not None and to_block is not None:
        if from_block >= to_block:
            raise click.UsageError("--from-block must be lower than --to-block.")
        fetch = partial(
            fetch_vault_balance_diff,
            vault=vault_address,
            from_block=from_block,
            to_block=to_block,
        )
    else:
        raise click.UsageError(
            "Pass either --tx-hash, or both --from-block and --to-block."
        )
    chain_id, ctx = _build_ctx(load_config(), vault_address, chain_id, None)
    try:
        result = fetch(ctx)
    except (ContractNotFoundError, NotPlasmaVaultError) as exc:
        raise click.UsageError(str(exc)) from exc
    document = build_vault_diff_json(result, CHAIN_NAMES.get(chain_id, str(chain_id)))
    if json_output:
        click.echo(json.dumps(document, indent=2))
    else:
        _print_vault_diff(document)
