#!/usr/bin/env python3
"""Regenerate ``src/ipor_fusion/fusion_errors.py`` from an ipor-fusion checkout.

Collects every ``error`` declaration of the Solidity files reachable by import
from ``contracts/`` (the contracts and the libraries they import, OpenZeppelin
included, resolved through the checkout's ``foundry.toml`` remappings) and
writes them as canonical ``Name(type,...)`` signatures: enums become ``uint8``,
contract, interface and library types ``address``, ``uint``/``int`` their
256-bit form, and structs the tuple of their fields' canonical forms. Type
names are matched without their qualifier, so the run stops when an error uses
a struct name declared with different fields elsewhere, or a name declared as
more than one of struct, enum, contract and user-defined value type. A name
that any import of the closure renames a symbol to (``import {A as B}``) stops
the run as well, even where a file declares that name itself: aliases are not
tracked per file, so the name may stand for another declaration. Any other
parameter type (a struct array, a user-defined value type) stops the run too,
because its canonical form needs the compiler.

The output also has a retired tuple: every signature of the previous output,
current or retired, that the checkout lacks. Reverts of older deployments that
declare those errors decode by name. The tuple never shrinks, so run this only
on a release commit: an error that only a feature branch declares would stay
retired for good.

    uv run python scripts/fusion_error_signatures.py ../ipor-fusion --source <commit>
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
import tomllib
from collections.abc import Container
from pathlib import Path

from eth_abi import is_encodable_type
from eth_abi.exceptions import ParseError
from eth_abi.grammar import normalize

_OUTPUT = Path(__file__).resolve().parent.parent / "src/ipor_fusion/fusion_errors.py"
_CURRENT_NAME = "FUSION_ERROR_SIGNATURES"
_RETIRED_NAME = "RETIRED_FUSION_ERROR_SIGNATURES"
#: What ``collect`` emits; nothing else may reach the rendered string literals.
_CANONICAL = re.compile(r"\w+\([\w,()\[\]]*\)")
_IMPORT = re.compile(r'^\s*import\s+(?:[^"\']*\s+from\s+)?["\']([^"\']+)["\']', re.M)
_IMPORTED_NAMES = re.compile(r"\bimport\s*\{([^}]*)\}")
_ALIAS = re.compile(r"\b\w+\s+as\s+(\w+)")
_ERROR = re.compile(r"\berror\s+(\w+)\s*\(([^)]*)\)\s*;")
_ENUM = re.compile(r"\benum\s+(\w+)")
_CONTRACT = re.compile(r"\b(?:abstract\s+)?(?:contract|interface|library)\s+(\w+)")
_STRUCT = re.compile(r"\bstruct\s+(\w+)\s*\{([^}]*)\}")
_VALUE_TYPE = re.compile(r"\btype\s+(\w+)\s+is\b")
_ELEMENTARY = re.compile(
    r"^(address|bool|string|bytes([1-9]|[12]\d|3[0-2])?|u?int(8|16|24|32|40|48|56|64"
    r"|72|80|88|96|104|112|120|128|136|144|152|160|168|176|184|192|200|208|216|224"
    r"|232|240|248|256)?)$"
)
_COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)


class _Resolver:
    """Forge's import resolution: relative paths, then the longest matching
    remapping, then the checkout root and each ``libs`` directory."""

    def __init__(self, root: Path) -> None:
        profile = tomllib.loads((root / "foundry.toml").read_text())["profile"]
        default = profile["default"]
        pairs = [entry.split("=", 1) for entry in default["remappings"]]
        self._root = root
        self._remappings = sorted(pairs, key=lambda pair: -len(pair[0]))
        self._bases = [root, *(root / lib for lib in default["libs"])]

    def __call__(self, spec: str, importer: Path) -> Path:
        if spec.startswith("."):
            return (importer.parent / spec).resolve()
        for prefix, target in self._remappings:
            if spec.startswith(prefix):
                return (self._root / (target + spec.removeprefix(prefix))).resolve()
        for base in self._bases:
            if (base / spec).is_file():
                return (base / spec).resolve()
        return (self._root / spec).resolve()


def _closure(root: Path) -> dict[Path, str]:
    resolve = _Resolver(root)
    pending = sorted((root / "contracts").rglob("*.sol"))
    sources: dict[Path, str] = {}
    while pending:
        path = pending.pop()
        if path in sources:
            continue
        if not path.is_file():
            raise SystemExit(f"unresolved import: {path}")
        text = _COMMENTS.sub("", path.read_text())
        sources[path] = text
        pending.extend(resolve(spec, path) for spec in _IMPORT.findall(text))
    return sources


def _type_name(declaration: str) -> str:
    # An array type runs to its last ``]``, whatever the spacing: ``uint [2] x``.
    if "[" in declaration and "]" in declaration:
        type_part = "".join(declaration[: declaration.rindex("]") + 1].split())
    else:
        type_part = declaration.split()[0]
    name = type_part.split(".")[-1]
    return f"{name}256" if name in ("uint", "int") else name


class _Types:
    """The user-defined type names of a source closure, by unqualified name."""

    def __init__(self, sources: dict[Path, str]) -> None:
        texts = sources.values()

        def names(pattern: re.Pattern[str]) -> set[str]:
            return {name for text in texts for name in pattern.findall(text)}

        self._aliases = {
            alias
            for text in texts
            for imported in _IMPORTED_NAMES.findall(text)
            for alias in _ALIAS.findall(imported)
        }
        self._enums = names(_ENUM)
        self._contracts = names(_CONTRACT)
        # Unrelated structs share names across the tree, so a conflict counts
        # only when an error uses the name.
        self._structs: dict[str, set[tuple[str, ...]]] = {}
        for text in texts:
            for name, body in _STRUCT.findall(text):
                fields = tuple(
                    _type_name(field) for field in body.split(";") if field.strip()
                )
                self._structs.setdefault(name, set()).add(fields)
        self._declared: dict[str, Container[str]] = {
            "struct": self._structs,
            "enum": self._enums,
            "contract": self._contracts,
            "user-defined value type": names(_VALUE_TYPE),
        }

    def canonical(self, param: str, where: str) -> str:
        kind = _type_name(param)
        if _ELEMENTARY.fullmatch(kind):
            return kind
        if kind in self._aliases:
            raise SystemExit(
                f"{where}: some import in the source tree renames a symbol to {kind!r}"
            )
        kinds = [label for label, names in self._declared.items() if kind in names]
        if len(kinds) > 1:
            raise SystemExit(f"{where}: {kind!r} is declared as {', '.join(kinds)}")
        if kind in self._structs:
            return self._struct(kind, where)
        if kind in self._enums:
            return "uint8"
        if kind in self._contracts:
            return "address"
        raise SystemExit(f"{where}: no canonical form for parameter type {kind!r}")

    def _struct(self, name: str, where: str) -> str:
        layouts = self._structs[name]
        if len(layouts) > 1:
            raise SystemExit(f"{where}: struct {name!r} has conflicting definitions")
        (fields,) = layouts
        inner = f"{where} -> {name}"
        return f"({','.join(self.canonical(field, inner) for field in fields)})"


def collect(root: Path) -> list[str]:
    sources = _closure(root)
    declared = _Types(sources)
    signatures: set[str] = set()
    for path, text in sources.items():
        for name, params in _ERROR.findall(text):
            param_types = [
                declared.canonical(p.strip(), f"{path}: {name}")
                for p in params.split(",")
                if p.strip()
            ]
            signatures.add(f"{name}({','.join(param_types)})")
    return sorted(signatures)


def retire(previous: set[str], current: set[str]) -> list[str]:
    """Every signature of ``previous`` that ``current`` lacks, sorted."""
    return sorted(previous - current)


def _is_canonical(signature: str) -> bool:
    """Whether the registry can register ``signature`` as written: the shape
    ``collect`` emits, with parameter types eth_abi encodes under these names."""
    if not _CANONICAL.fullmatch(signature):
        return False
    params = signature[signature.index("(") :]
    if params == "()":
        return True
    try:
        return is_encodable_type(params) and normalize(params) == params
    except ParseError:
        return False


def _read_tuple(path: Path, name: str, value: ast.expr) -> set[str]:
    try:
        signatures = ast.literal_eval(value)
    except (ValueError, TypeError, RecursionError) as error:
        raise SystemExit(f"{path}: {name} is not a literal: {error}") from error
    if not isinstance(signatures, tuple) or not all(
        isinstance(signature, str) and _is_canonical(signature)
        for signature in signatures
    ):
        raise SystemExit(f"{path}: {name} is not a tuple of canonical signatures")
    return set(signatures)


def read_previous(path: Path) -> tuple[set[str], set[str]]:
    """The current and retired signatures of a previous output, read without
    importing it.  A missing file or retired tuple reads as empty.  Anything
    else that is not a tuple of canonical signatures stops the run."""
    if not path.exists():
        return set(), set()
    try:
        module = ast.parse(path.read_text())
    except (SyntaxError, ValueError) as error:
        raise SystemExit(f"{path}: not Python source: {error}") from error
    found: dict[str, set[str]] = {}
    for node in module.body:
        if isinstance(node, ast.AnnAssign | ast.Assign) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and target.id in (
                    _CURRENT_NAME,
                    _RETIRED_NAME,
                ):
                    found[target.id] = _read_tuple(path, target.id, node.value)
    if _CURRENT_NAME not in found:
        raise SystemExit(f"{path}: no {_CURRENT_NAME}")
    return found[_CURRENT_NAME], found.get(_RETIRED_NAME, set())


def _render_tuple(signatures: list[str]) -> str:
    """A tuple literal laid out as ``ruff format`` lays it out."""
    if not signatures:
        return "()"
    return "(\n" + "".join(f'    "{signature}",\n' for signature in signatures) + ")"


def render(signatures: list[str], retired_signatures: list[str], source: str) -> str:
    return f'''"""Custom errors of the IPOR Fusion contracts and the libraries they import
(OpenZeppelin included), registered by :mod:`ipor_fusion.errors` so revert data
decodes by name (``AccessManagedUnauthorized(0x...)``, ``UnsupportedFuse()``)
instead of a bare selector.

Generated by ``scripts/fusion_error_signatures.py``; do not edit by hand.
``{_CURRENT_NAME}`` holds the errors of ipor-fusion {source}.
``{_RETIRED_NAME}`` holds the errors that earlier ipor-fusion
sources declare and this one lacks, so reverts of older deployments decode by
name.
"""

#: ``Name(type,...)`` signatures, sorted; the selector is the keccak of each.
{_CURRENT_NAME}: tuple[str, ...] = {_render_tuple(signatures)}

#: Signatures that earlier ipor-fusion sources declare and this one lacks, sorted.
{_RETIRED_NAME}: tuple[str, ...] = {_render_tuple(retired_signatures)}
'''


def main() -> None:
    parser = argparse.ArgumentParser(description="Regenerate fusion_errors.py.")
    parser.add_argument("checkout", type=Path, help="ipor-fusion checkout")
    parser.add_argument(
        "--source", required=True, help="what the checkout is, e.g. a commit"
    )
    args = parser.parse_args()
    signatures = collect(args.checkout.resolve())
    previous_current, previous_retired = read_previous(_OUTPUT)
    retired_signatures = retire(previous_current | previous_retired, set(signatures))
    _OUTPUT.write_text(render(signatures, retired_signatures, args.source))
    print(
        f"{len(signatures)} current, {len(retired_signatures)} retired"
        f" signatures -> {_OUTPUT}",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
