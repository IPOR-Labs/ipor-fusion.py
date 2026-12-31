from __future__ import annotations

import click

from ipor_fusion.cli.config_store import (
    FusionConfig,
    load_config,
    provider_chain,
    save_config,
)
from ipor_fusion.redaction import mask_provider_url
from ipor_fusion.types import ChainId


@click.group()
def config() -> None:
    """Manage CLI configuration."""


@config.command("set-provider")
@click.argument("url")
@click.option(
    "--chain-id",
    type=click.IntRange(min=1),
    default=None,
    help="Chain ID the node must serve (auto-detected from URL if omitted).",
)
def set_provider(url: str, chain_id: ChainId | None) -> None:
    """Set RPC provider URL for a chain (chain ID auto-detected via eth_chainId).

    With --chain-id, a node that serves another chain is refused; one that does
    not answer is saved unchecked."""
    try:
        chain, message = provider_chain(url, chain_id)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from None
    if chain_id is None:
        click.echo(f"Detected chain ID: {chain}")

    cfg = load_config()
    cfg.providers[str(chain)] = url
    save_config(cfg)
    click.echo(message)


@config.command("set-etherscan-key")
@click.argument("api_key")
def set_etherscan_key(api_key: str) -> None:
    """Set Etherscan API key (works for all chains via Etherscan V2)."""
    cfg = load_config()
    cfg.etherscan_api_key = api_key
    save_config(cfg)
    click.echo("Etherscan API key set.")


@config.command("show")
def show() -> None:
    """Display current configuration (provider URLs masked to scheme and host)."""
    cfg = load_config()
    _print_config(cfg)


def _print_config(cfg: FusionConfig) -> None:
    click.echo("Providers:")
    if cfg.providers:
        for chain_id, url in cfg.providers.items():
            click.echo(f"  Chain {chain_id}: {mask_provider_url(url)}")
    else:
        click.echo("  (none)")

    click.echo("\nSaved vaults:")
    if cfg.vaults:
        for vault in cfg.vaults:
            click.echo(f"  [{vault.chain_id}] {vault.label}: {vault.address}")
    else:
        click.echo("  (none)")

    click.echo(
        f"\nEtherscan API key: {'***' if cfg.etherscan_api_key else '(not set)'}"
    )
