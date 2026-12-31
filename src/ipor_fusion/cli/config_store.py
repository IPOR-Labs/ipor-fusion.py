from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import click
import requests
from eth_typing import ChecksumAddress
from eth_utils import is_address, to_checksum_address
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from ipor_fusion.core.rpc import RpcClient
from ipor_fusion.errors import RpcError
from ipor_fusion.redaction import mask_provider_url
from ipor_fusion.types import ChainId


def _xdg_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))


CONFIG_DIR = _xdg_config_home() / "ipor-fusion"
CONFIG_FILE = CONFIG_DIR / "config.json"

CONFIG_VERSION = 1

# How long ``set-provider`` waits to check a node against a chain it was told.
CHECK_TIMEOUT_S = 5.0
# What means the node did not say which chain it serves: no usable HTTP answer,
# or an answer that is an error or no chain id.
_NO_CHAIN_ANSWER = (requests.RequestException, RpcError)


class VaultEntry(BaseModel):
    address: ChecksumAddress
    label: str
    chain_id: ChainId

    @field_validator("address", mode="before")
    @classmethod
    def _checksum(cls, value: object) -> object:
        # Configs written before 4.0 may hold any spelling; a value that is not
        # an address is left for the commands to report, not for every load to fail.
        if isinstance(value, str) and is_address(value):
            return to_checksum_address(value)
        return value


class FusionConfig(BaseModel):
    providers: dict[str, str] = Field(default_factory=dict)
    etherscan_api_key: str | None = None
    vaults: list[VaultEntry] = Field(default_factory=list)
    version: int = CONFIG_VERSION

    @model_validator(mode="before")
    @classmethod
    def _migrate_legacy(cls, data: object) -> object:
        # Drops fields removed in earlier migrations; missing keys fall back to
        # the field defaults declared above.
        if isinstance(data, dict):
            data.pop("default_vault", None)
        return data


def _describe_invalid_fields(exc: ValidationError) -> str:
    """Which fields failed and why, never their values: the file holds API keys."""
    return "\n".join(
        f"  {'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
        for error in exc.errors(
            include_input=False, include_url=False, include_context=False
        )
    )


def load_config() -> FusionConfig:
    if not CONFIG_FILE.exists():
        return FusionConfig()
    try:
        return FusionConfig.model_validate_json(CONFIG_FILE.read_text(encoding="utf-8"))
    except ValidationError as exc:
        raise click.ClickException(
            f"Config {CONFIG_FILE} is invalid:\n{_describe_invalid_fields(exc)}\n"
            "Fix the file manually or delete it to start fresh."
        ) from exc
    except json.JSONDecodeError as exc:
        raise click.ClickException(
            f"Config {CONFIG_FILE} is not valid JSON: {exc}. "
            "Fix the file manually or delete it to start fresh."
        ) from exc


def save_config(config: FusionConfig) -> None:
    content = config.model_dump_json(indent=2)
    try:
        CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        # The file holds API keys: owner-only before the first byte is written.
        # touch sets the mode of a new file only. Writing in place keeps a
        # symlinked config a symlink.
        CONFIG_FILE.touch(mode=0o600)
        mode = stat.S_IMODE(CONFIG_FILE.stat().st_mode)
        if mode & 0o077:
            CONFIG_FILE.chmod(mode & 0o700)
        CONFIG_FILE.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise click.ClickException(
            f"Cannot save config {CONFIG_FILE}: {exc.strerror}"
        ) from exc


def require_provider_chain(served: ChainId, chain_id: ChainId) -> None:
    """Refuse a provider saved for ``chain_id`` that answers as ``served``:
    every read would be another chain's, shown as ``chain_id``'s."""
    if served != chain_id:
        raise ValueError(
            f"The provider configured for chain {chain_id} serves chain {served},"
            f" not chain {chain_id}. Set it with: fusion config set-provider <url>"
        )


class _OneAttemptRpcClient(RpcClient):
    def _post(self, body: bytes, *, attempts: int) -> bytes:
        return super()._post(body, attempts=1)


def provider_chain(url: str, chain_id: ChainId | None) -> tuple[ChainId, str]:
    """The chain to save ``url`` under, and the message saying it is saved.
    Without ``chain_id`` the node names the chain and has to answer. With one, a
    node answering as another chain is refused (ValueError) and a node that does
    not answer is taken at the caller's word, which the message says. No message
    holds more of the URL than its scheme and host."""
    if chain_id is None:
        try:
            chain_id = RpcClient(url).chain_id()
        except _NO_CHAIN_ANSWER as exc:
            # ``from None`` and no text of ``exc``: it may quote the URL.
            raise ValueError(
                f"Could not read the chain id from {mask_provider_url(url)} "
                f"({type(exc).__name__}). Check the URL, or give the chain id to "
                "save it unchecked."
            ) from None
        return chain_id, f"Provider for chain {chain_id} set."
    saved = f"Provider for chain {chain_id} set."
    try:
        served = _OneAttemptRpcClient(url, timeout_s=CHECK_TIMEOUT_S).chain_id()
    except _NO_CHAIN_ANSWER as exc:
        return chain_id, (
            f"{saved} The chain was not checked: the node did not answer with a "
            f"chain id ({type(exc).__name__})."
        )
    if served != chain_id:
        raise ValueError(
            f"The node serves chain {served}, not chain {chain_id}: nothing saved."
        )
    return chain_id, saved


def resolve_chain_id(
    cfg: FusionConfig, vault_address: str, chain_id: ChainId | None
) -> ChainId | None:
    """The chain a command or tool runs on: the one given, else the saved
    vault's, else the chain of the only configured provider; None when none
    applies. The CLI and the MCP server share it so both resolve alike."""
    if chain_id is not None:
        return chain_id
    if entry := next(
        (v for v in cfg.vaults if v.address.lower() == vault_address.lower()),
        None,
    ):
        return entry.chain_id
    if len(cfg.providers) == 1:
        return ChainId(int(next(iter(cfg.providers))))
    return None
