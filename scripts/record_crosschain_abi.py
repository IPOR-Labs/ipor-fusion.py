"""Record the ABI of one crosschain deployment set in
``tests/fixtures/crosschain_abi.json``, which
``tests/test_crosschain_deployed_abi.py`` holds the SDK to.

After a redeployment, run it once for the new set, with a contracts checkout
that has its dependencies installed, and name the factory addresses::

    uv run python scripts/record_crosschain_abi.py ANCHOR_BAND \\
        ~/ipor-fusion 6f107691 --solc ~/.svm/0.8.30/solc-0.8.30 \\
        --factory ccip=0x... --factory stargate=0x...

The first argument is the ``CrosschainFactoryAbi`` member of the set.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

FIXTURE = Path(__file__).parent.parent / "tests/fixtures/crosschain_abi.json"
ROOTS = ("contracts/crosschain", "contracts/fuses/crosschain")
#: The events registry of the SDK covers the CCIP contracts and shared libraries.
EVENT_ROOTS = ("contracts/crosschain/ccip/", "contracts/crosschain/lib/")
CONTRACTS = (
    "CcipCrosschainExecutor",
    "CcipCrosschainDispatcher",
    "CcipCrosschainFactory",
    "CcipCrosschainSupplyFuse",
    "CcipCrosschainCommandFuse",
    "StargateCrosschainExecutor",
    "StargateCrosschainDispatcher",
    "StargateCrosschainFactory",
    "StargateCrosschainSupplyFuse",
    "StargateCrosschainCommandFuse",
    "CrosschainClaimFuse",
)


def _run(*command: str, cwd: Path, data: bytes | None = None) -> bytes:
    return subprocess.run(  # noqa: S603 - the maintainer's own tools
        command, cwd=cwd, input=data, capture_output=True, check=True
    ).stdout


def _compile(checkout: Path, revision: str, solc: str) -> dict[str, Any]:
    remappings = _run("forge", "remappings", cwd=checkout).decode().split()
    with tempfile.TemporaryDirectory() as directory:
        sources = Path(directory)
        archive = _run("git", "archive", revision, "contracts", cwd=checkout)
        _run("tar", "x", cwd=sources, data=archive)
        for dependencies in ("lib", "node_modules"):
            (sources / dependencies).symlink_to(checkout.resolve() / dependencies)
        files = [
            str(path.relative_to(sources))
            for root in ROOTS
            for path in (sources / root).rglob("*.sol")
        ]
        standard_json = {
            "language": "Solidity",
            "sources": {name: {"urls": [name]} for name in files},
            "settings": {
                "remappings": remappings,
                "evmVersion": "cancun",
                "outputSelection": {"*": {"*": ["abi"]}},
            },
        }
        output = json.loads(
            _run(
                solc,
                "--standard-json",
                "--base-path",
                ".",
                "--allow-paths",
                str(checkout.resolve()),
                cwd=sources,
                data=json.dumps(standard_json).encode(),
            )
        )
    errors = [e for e in output.get("errors", []) if e["severity"] == "error"]
    if errors:
        raise SystemExit(errors[0]["formattedMessage"])
    return output["contracts"]


def _type(parameter: dict[str, Any]) -> str:
    kind = parameter["type"]
    if not kind.startswith("tuple"):
        return kind
    members = ",".join(map(_type, parameter["components"]))
    return f"({members}){kind.removeprefix('tuple')}"


def _signature(entry: dict[str, Any]) -> str:
    return f"{entry['name']}({','.join(map(_type, entry['inputs']))})"


def _record(compiled: dict[str, Any]) -> dict[str, Any]:
    functions: dict[str, dict[str, list[str]]] = {}
    events: set[str] = set()
    errors: set[str] = set()
    for source, contracts in compiled.items():
        if not source.startswith("contracts/"):
            continue
        for name, contract in contracts.items():
            for entry in contract["abi"]:
                if entry["type"] == "error":
                    errors.add(_signature(entry))
                elif entry["type"] == "event" and source.startswith(EVENT_ROOTS):
                    events.add(_signature(entry))
            if name in CONTRACTS:
                functions[name] = {
                    _signature(entry): [_type(o) for o in entry["outputs"]]
                    for entry in contract["abi"]
                    if entry["type"] == "function"
                }
    missing = set(CONTRACTS) - set(functions)
    if missing:
        raise SystemExit(f"contracts not found: {sorted(missing)}")
    return {
        "functions": {
            name: dict(sorted(functions[name].items())) for name in CONTRACTS
        },
        "events": sorted(events),
        "errors": sorted(errors),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Record a crosschain ABI set")
    parser.add_argument("abi", help="CrosschainFactoryAbi member")
    parser.add_argument("checkout", type=Path)
    parser.add_argument("revision")
    parser.add_argument("--solc", default="solc")
    parser.add_argument("--factory", action="append", required=True)
    args = parser.parse_args()

    revision = _run("git", "rev-parse", args.revision, cwd=args.checkout).decode()
    fixture = json.loads(FIXTURE.read_text()) if FIXTURE.exists() else {}
    fixture[args.abi] = {
        "contracts_revision": revision.strip(),
        "factories": dict(pair.split("=", 1) for pair in args.factory),
        **_record(_compile(args.checkout, args.revision, args.solc)),
    }
    FIXTURE.write_text(json.dumps(fixture, indent=1) + "\n")


if __name__ == "__main__":
    main()
