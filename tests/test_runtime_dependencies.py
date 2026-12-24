"""The package runs on its declared runtime dependencies alone.

The development environment installs every extra and the ``dev`` group, so a
module that imports one of those, or a dependency that only an extra brings in,
works there and fails for a client. The probes below run with every
distribution outside the runtime closure made unimportable.
"""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from importlib.metadata import distribution, packages_distributions

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

_BLOCKER = """
import json, sys

blocked = frozenset(json.loads(sys.argv[1]))


class _Blocker:
    def find_spec(self, name, path=None, target=None):
        if name.partition(".")[0] in blocked:
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)


sys.meta_path.insert(0, _Blocker())
"""


def _closure(*extras: str) -> set[str]:
    """The distributions that ``pip install ipor-fusion[extras]`` installs."""
    seen: set[tuple[str, str]] = set()
    pending = [("ipor-fusion", extra) for extra in ("", *extras)]
    while pending:
        name, extra = pending.pop()
        if (name, extra) in seen:
            continue
        seen.add((name, extra))
        for line in distribution(name).requires or ():
            requirement = Requirement(line)
            marker = requirement.marker
            if marker is not None and not marker.evaluate({"extra": extra}):
                continue
            dependency = canonicalize_name(requirement.name)
            pending += [(dependency, wanted) for wanted in ("", *requirement.extras)]
    return {name for name, _ in seen}


def _run(probe: str, *extras: str) -> subprocess.CompletedProcess[str]:
    installed = _closure(*extras)
    blocked = [
        module
        for module, owners in packages_distributions().items()
        if installed.isdisjoint(map(canonicalize_name, owners))
    ]
    return subprocess.run(  # noqa: S603 - our interpreter, our source
        [
            sys.executable,
            "-c",
            _BLOCKER + textwrap.dedent(probe),
            json.dumps(blocked),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


_IMPORT_ALL = """
import importlib, pkgutil
import ipor_fusion

for module in pkgutil.walk_packages(ipor_fusion.__path__, "ipor_fusion."):
    if not module.name.startswith(EXCLUDED):
        importlib.import_module(module.name)
"""

_READ_AND_BUILD = """
from ipor_fusion import ERC20, Amount, RpcClient, Web3Context, parse_checksum_address

OWNER = parse_checksum_address("0x70997970C51812dc3A010C7d01b50e0d17dc79C8")
TOKEN = parse_checksum_address("0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913")
ANSWERS = {
    "eth_call": "0x" + "00" * 31 + "07",
    "eth_getTransactionCount": "0x5",
    "eth_gasPrice": "0x3b9aca00",
    "eth_maxPriorityFeePerGas": "0x1",
    "eth_estimateGas": "0x5208",
}


class Node(RpcClient):
    def request(self, method, params):
        return ANSWERS[method]

    def get_block(self, block):
        return {"baseFeePerGas": 1}


ctx = Web3Context(Node("http://node.invalid"), 8453, signer=OWNER)
assert ERC20(TOKEN).balance_of(OWNER).call(ctx) == 7
assert ERC20(TOKEN).transfer(OWNER, Amount(1)).build_transaction(ctx)["nonce"] == 5
"""

_WITH_KEY = """
from ipor_fusion import RpcClient, Web3Context

for signer in (None, "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"):
    try:
        ctx = Web3Context(
            RpcClient("http://node.invalid"), 1, signer=signer, private_key="0x" + "11" * 32
        )
    except ImportError as exc:
        print(exc)
    else:
        print(ctx.signer)
"""


def test_the_closure_tells_the_extras_apart() -> None:
    runtime = _closure()
    assert {"eth-utils", "requests", "pycryptodome"} <= runtime
    assert runtime.isdisjoint({"web3", "eth-account", "click", "mcp", "pytest"})
    assert "eth-account" in _closure("signer")


@pytest.mark.parametrize(
    ("extras", "excluded"),
    (
        ((), ("ipor_fusion.cli", "ipor_fusion.mcp")),
        (("cli",), ("ipor_fusion.mcp",)),
        (("mcp",), ("ipor_fusion.none",)),
    ),
    ids=("library", "cli", "mcp"),
)
def test_every_module_imports_with_only_its_own_extra(
    extras: tuple[str, ...], excluded: tuple[str, ...]
) -> None:
    done = _run(_IMPORT_ALL.replace("EXCLUDED", repr(excluded)), *extras)
    assert done.returncode == 0, done.stderr


def test_reading_and_building_need_no_extra() -> None:
    done = _run(_READ_AND_BUILD)
    assert done.returncode == 0, done.stderr


def test_a_private_key_names_the_missing_extra() -> None:
    done = _run(_WITH_KEY)
    assert done.returncode == 0, done.stderr
    assert done.stdout.count("pip install 'ipor-fusion[signer]'") == 2


def test_a_private_key_works_with_the_signer_extra() -> None:
    done = _run(_WITH_KEY, "signer")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "0x19E7E376E7C213B7E7e7e46cc70A5dD086DAff2A",
        "0x70997970C51812dc3A010C7d01b50e0d17dc79C8",
    ]
