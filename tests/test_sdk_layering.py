"""The SDK core never depends on its CLI layer, and the MCP server reaches
into it only for the shared user config. ``ipor_fusion.core`` sits below the
fuse encoders and the crosschain packages: they build on it, never the reverse.

The vault read, validation, vault-info and market modules are library API: they must
import without click (the ``cli`` extra) and without loading
``ipor_fusion.cli``.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

import ipor_fusion.core as core_pkg

CORE_MODULES = [
    "ipor_fusion",
    "ipor_fusion.cache",
    "ipor_fusion.explorer",
    "ipor_fusion.market_info",
    "ipor_fusion.morpho_api",
    "ipor_fusion.readers.unpriceable",
    "ipor_fusion.validation",
    "ipor_fusion.vault_data",
    "ipor_fusion.vault_info",
]

_PROBE = """
import importlib, sys

class _Blocked:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] == "click":
            raise ImportError(f"blocked: {name}")
        return None

sys.meta_path.insert(0, _Blocked())
for module in sys.argv[1:]:
    importlib.import_module(module)
leaked = sorted(m for m in sys.modules if m.startswith("ipor_fusion.cli"))
assert not leaked, leaked
"""


# A fresh interpreter, since anything the test process already imported (click,
# ipor_fusion.cli) would pass unseen. One for all modules: importing any of them
# runs ``ipor_fusion/__init__`` first, which imports the rest, so separate
# processes would load the same set. Both checks (the click block and the
# ipor_fusion.cli assert) see everything the modules load together. A blocked
# click import fails with its import chain; a leaked CLI module is listed by
# name. An interpreter start costs seconds on a slow filesystem, once per process.
def test_core_modules_import_without_the_cli_layer() -> None:
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", _PROBE, *CORE_MODULES],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_mcp_server_loads_only_the_cli_config() -> None:
    probe = """
import sys
import ipor_fusion.mcp.server
loaded = sorted(m for m in sys.modules if m.startswith("ipor_fusion.cli"))
assert loaded == ["ipor_fusion.cli", "ipor_fusion.cli.config_store"], loaded
"""
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", probe], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "path",
    sorted(Path(core_pkg.__file__).parent.glob("*.py")),
    ids=lambda path: path.stem,
)
def test_core_imports_neither_fuses_nor_crosschain(path: Path) -> None:
    imported = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
        elif isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
    offenders = [
        name
        for name in imported
        if name.startswith(("ipor_fusion.fuses", "ipor_fusion.crosschain"))
    ]
    assert not offenders, f"core/{path.name} imports {offenders}"


# Every module that touches the web3 client, and what it takes from it. web3 is
# the JSON-RPC transport only: hashing, checksums and address checks come from
# eth_utils, and the types and exceptions below are the ones transport answers
# carry. The comparisons are exact, so a use that goes away leaves its list too.
WEB3_CLIENT_IMPORTS = {
    "cli/config_cmd.py": {"web3.Web3"},
    "core/context.py": {
        "web3.Web3",
        "web3.middleware.ExtraDataToPOAMiddleware",
        "web3.middleware.Web3Middleware",
        "web3.providers.rpc.utils.ExceptionRetryConfiguration",
        "web3.providers.rpc.utils.REQUEST_RETRY_ALLOWLIST",
        "web3.providers.rpc.utils.check_if_retry_on_failure",
    },
    "core/logs.py": {"web3.Web3"},
    "core/simulation.py": {"web3.Web3", "web3.utils.address.get_create_address"},
    "crosschain/ccip/quote.py": {"web3.Web3"},
    "crosschain/simulation.py": {"web3.Web3"},
    "errors.py": {"web3.Web3"},
    "mcp/server.py": {"web3.Web3"},
}
WEB3_EXCEPTIONS = {
    "BadFunctionCallOutput",
    "BlockNotFound",
    "ContractLogicError",
    "ContractPanicError",
    "ProviderConnectionError",
    "TimeExhausted",
    "Web3Exception",
    "Web3RPCError",
}
WEB3_TYPES = {
    "BlockIdentifier",
    "FilterParams",
    "LogReceipt",
    "MakeBatchRequestFn",
    "MakeRequestFn",
    "Nonce",
    "RPCEndpoint",
    "RPCResponse",
    "Timestamp",
    "TxParams",
    "TxReceipt",
    "Wei",
}


def _web3_uses(source: str) -> tuple[set[str], set[str]]:
    """The dotted names ``source`` imports from web3, and the attributes it
    reads off the ``Web3`` class."""
    imported, attributes = set(), set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            if (node.module or "").split(".")[0] == "web3":
                imported.update(f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            imported.update(
                alias.name for alias in node.names if alias.name.split(".")[0] == "web3"
            )
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == "Web3":
                attributes.add(node.attr)
    return imported, attributes


def test_web3_is_only_the_transport() -> None:
    root = Path(core_pkg.__file__).parent.parent
    clients: dict[str, set[str]] = {}
    shared: set[str] = set()
    attributes: set[str] = set()
    for path in root.rglob("*.py"):
        imported, used = _web3_uses(path.read_text())
        attributes |= used
        typing_only = {
            name
            for name in imported
            if name.startswith(("web3.types.", "web3.exceptions."))
        }
        shared |= typing_only
        if imported - typing_only:
            clients[path.relative_to(root).as_posix()] = imported - typing_only
    assert clients == WEB3_CLIENT_IMPORTS
    assert shared == {f"web3.exceptions.{name}" for name in WEB3_EXCEPTIONS} | {
        f"web3.types.{name}" for name in WEB3_TYPES
    }
    assert attributes == {"HTTPProvider"}, "take helpers from eth_utils"
