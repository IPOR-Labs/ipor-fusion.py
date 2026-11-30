"""The collection floor fails for each shortfall it exists to catch."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from _collection_floor import FLOOR_FILE, OPTION, Floor, floor_errors, load_floors

ROOT = Path(__file__).resolve().parent.parent
FILE = "tests/test_gate.py"
FLOORS = {FILE: Floor(min_items=3, functions=frozenset({"test_a", "test_b"}))}
COLLECTED = [
    f"{FILE}::test_a[0]",
    f"{FILE}::test_a[1]",
    f"{FILE}::TestGroup::test_b",
]


def test_a_collection_at_the_floor_passes():
    assert floor_errors(COLLECTED, FLOORS) == []


def test_a_missing_file_fails():
    assert floor_errors([], FLOORS) == [
        f"{FILE}: collected 0, floor 3",
        f"{FILE}: missing test_a, test_b",
    ]


def test_a_collapsed_parametrization_fails():
    assert floor_errors(COLLECTED[1:], FLOORS) == [f"{FILE}: collected 2, floor 3"]


def test_a_renamed_gate_test_fails_even_above_the_count():
    renamed = [*COLLECTED[:2], f"{FILE}::TestGroup::test_c", f"{FILE}::test_d"]
    assert floor_errors(renamed, FLOORS) == [f"{FILE}: missing test_b"]


def test_every_floor_names_a_file_that_exists():
    floors = load_floors(FLOOR_FILE)
    assert floors
    assert [name for name in floors if not (ROOT / name).is_file()] == []


def _collect(*args: str) -> subprocess.CompletedProcess[str]:
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in {"PYTEST_ADDOPTS", "PYTEST_XDIST_WORKER"}
    }
    return subprocess.run(  # noqa: S603 - fixed argv, the test's own interpreter
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "--no-cov",
            "-p",
            "no:cacheprovider",
            OPTION,
            *args,
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def test_the_whole_suite_meets_its_floor():
    result = _collect()
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    assert "collection floor" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        (("-k", "abuse"), "-k selects a partial run"),
        (("-m", "mcp"), "-m selects a partial run"),
        (("tests/test_substrates.py",), "explicit paths"),
        (("-o", "testpaths=tests/test_substrates.py"), "-o"),
        (("-o", "python_files=test_sub*.py"), "-o"),
    ],
)
def test_a_partial_run_is_refused(args: tuple[str, ...], reason: str):
    result = _collect(*args)
    output = result.stdout[-1000:] + result.stderr[-1000:]
    assert result.returncode == pytest.ExitCode.USAGE_ERROR, output
    assert f"collection floor: {reason}" in result.stderr, output
