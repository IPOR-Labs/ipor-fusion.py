from __future__ import annotations

import os
import sys

import click
import requests

from ipor_fusion.cli.address_cmd import address
from ipor_fusion.cli.changelog_cmd import changelog
from ipor_fusion.cli.config_cmd import config
from ipor_fusion.cli.diff_cmd import diff
from ipor_fusion.cli.fuse_cmd import fuse
from ipor_fusion.cli.market_cmd import market
from ipor_fusion.cli.preflight_cmd import preflight
from ipor_fusion.cli.vault_cmd import vault
from ipor_fusion.redaction import redact_provider_urls


class _RedactingGroup(click.Group):
    """Click prints a `ClickException` itself, before `main` could see it."""

    def invoke(self, ctx: click.Context) -> object:
        try:
            return super().invoke(ctx)
        except click.ClickException as exc:
            exc.message = redact_provider_urls(exc.message)
            raise


@click.group(cls=_RedactingGroup)
@click.version_option(package_name="ipor_fusion")
@click.option("--verbose", "-v", is_flag=True, help="Print RPC call details.")
@click.option("--quiet", "-q", is_flag=True, help="Suppress non-essential output.")
@click.option("--no-color", is_flag=True, help="Disable colored output.")
@click.pass_context
def cli(ctx: click.Context, verbose: bool, quiet: bool, no_color: bool) -> None:
    """IPOR Fusion CLI — inspect and manage Plasma Vaults."""
    ctx.ensure_object(dict)
    ctx.obj["verbose"] = verbose
    ctx.obj["quiet"] = quiet
    if no_color or os.environ.get("NO_COLOR"):
        ctx.color = False
        ctx.obj["no_color"] = True
    else:
        ctx.obj["no_color"] = False


cli.add_command(address)
cli.add_command(changelog)
cli.add_command(config)
cli.add_command(fuse)
cli.add_command(market)
cli.add_command(vault)
vault.add_command(diff)
vault.add_command(preflight)


def main() -> None:
    """Entry point with user-friendly exception handling."""
    try:
        cli()
    except KeyboardInterrupt:
        sys.exit(130)
    except click.UsageError:
        raise
    except (ConnectionError, requests.ConnectionError) as exc:
        msg = redact_provider_urls(str(exc))
        click.secho(f"Connection failed: {msg}. Check your provider URL.", fg="red")
        sys.exit(1)
    except ValueError as exc:
        msg = redact_provider_urls(str(exc))
        if "address" in msg.lower():
            click.secho(f"Invalid address: {msg}", fg="red")
        else:
            click.secho(f"Error: {msg}", fg="red")
        sys.exit(1)
    except Exception as exc:
        click.secho(f"Error: {redact_provider_urls(str(exc))}", fg="red")
        sys.exit(1)
