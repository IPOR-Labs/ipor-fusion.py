"""Collection floor for the suites that act as gates.

``pytest --collect-only --no-cov --collection-floor`` (CI runs it before the
tests) fails when a protected suite collects fewer items than its reviewed
floor or no longer defines a test function the floor names: a deleted file, a
module-level skip, a collapsed parametrization or a renamed gate test turns
red before review, where a green run would hide it. A floor is raised or
lowered by editing ``fixtures/collection_floor.json`` in review, never by a
tool.

The check needs the whole suite collected in one process, so the run must
not select (``-k``, ``-m``, paths, ``--lf``, ``--deselect``, ...) or
distribute (xdist) tests; a focused run simply leaves the option off.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest

FLOOR_FILE = Path(__file__).parent / "fixtures" / "collection_floor.json"
OPTION = "--collection-floor"
# The ini settings that decide which files, classes and functions are tests.
# pytest's own flags (--strict-markers) also land in override_ini, so only
# these keys are refused.
_COLLECTION_SETTINGS = {
    "testpaths",
    "python_files",
    "python_classes",
    "python_functions",
    "norecursedirs",
    "collect_imported_tests",
    "confcutdir",
    "addopts",
}


@dataclass(frozen=True)
class Floor:
    """The reviewed minimum of one protected test file."""

    min_items: int
    functions: frozenset[str]


def load_floors(path: Path = FLOOR_FILE) -> dict[str, Floor]:
    raw = json.loads(path.read_text())
    return {
        name: Floor(entry["min_items"], frozenset(entry["functions"]))
        for name, entry in raw.items()
    }


def _function_name(nodeid: str) -> str:
    return nodeid.split("::")[-1].split("[", 1)[0]


def floor_errors(nodeids: Iterable[str], floors: Mapping[str, Floor]) -> list[str]:
    """Every way the collected node ids fall short of the floors."""
    counts: Counter[str] = Counter()
    functions: dict[str, set[str]] = {}
    for nodeid in nodeids:
        path = nodeid.split("::", 1)[0]
        counts[path] += 1
        functions.setdefault(path, set()).add(_function_name(nodeid))
    errors = []
    for path, floor in sorted(floors.items()):
        if counts[path] < floor.min_items:
            errors.append(f"{path}: collected {counts[path]}, floor {floor.min_items}")
        missing = floor.functions - functions.get(path, set())
        if missing:
            errors.append(f"{path}: missing {', '.join(sorted(missing))}")
    return errors


def selection_errors(config: pytest.Config) -> list[str]:
    """The options that would make the collection partial."""
    option = config.option
    # Plugins own some of these options (cacheprovider, stepwise, xdist): a
    # run with the plugin disabled has no attribute for them, so nothing to refuse.
    selected = {
        "-k": option.keyword,
        "-m": option.markexpr,
        "--lf": getattr(option, "lf", False),
        "--ff": getattr(option, "failedfirst", False),
        "--sw": getattr(option, "stepwise", False),
        "--deselect": option.deselect,
        "--ignore": option.ignore,
        "--ignore-glob": option.ignore_glob,
        "-n": getattr(option, "numprocesses", None),
    }
    errors = [
        f"{name} selects a partial run" for name, value in selected.items() if value
    ]
    if config.args_source is not pytest.Config.ArgsSource.TESTPATHS:
        errors.append(f"explicit paths {config.args} select a partial run")
    # -o can narrow what is collected, and -c or a nearer config file can
    # replace pytest.ini; the floor holds only for the reviewed configuration.
    narrowing = [
        entry
        for entry in option.override_ini or []
        if entry.split("=", 1)[0].strip() in _COLLECTION_SETTINGS
    ]
    if narrowing:
        errors.append(f"-o {narrowing} overrides how tests are collected")
    if config.inipath != config.rootpath / "pytest.ini":
        errors.append(f"configuration {config.inipath} is not the reviewed pytest.ini")
    if config.args != [str(config.rootpath / "tests")] and config.args != ["tests"]:
        errors.append(f"collection roots {config.args} are not tests/")
    return errors


def check(session: pytest.Session) -> None:
    """Raise a usage error unless the whole collection meets every floor."""
    errors = selection_errors(session.config)
    if not errors:
        if not session.items:
            errors.append("nothing was collected")
        errors += floor_errors((item.nodeid for item in session.items), load_floors())
    if errors:
        raise pytest.UsageError("collection floor: " + "; ".join(errors))
