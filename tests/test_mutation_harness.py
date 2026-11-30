"""Negative controls: infrastructure failures are never mutation kills."""

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from _mutation import (
    HarnessError,
    Mutation,
    apply_mutation,
    child_environment,
    load_corpus,
    run_witness,
)

TARGET = Mutation(
    "fixture",
    "src/fixture_target.py",
    "value",
    "return 1",
    "return 2",
    "test_fixture.py::test_value",
    "assert observed == 1",
)


@pytest.fixture
def fixture_root(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / TARGET.path).write_text("def value():\n    return 1\n")
    (tmp_path / "test_fixture.py").write_text(
        "from fixture_target import value\ndef test_value():\n    observed = value()\n    assert observed == 1\n"
    )
    shutil.copyfile(
        Path(__file__).with_name("_mutation_probe.py"),
        tmp_path / "tests/_mutation_probe.py",
    )
    (tmp_path / "isolated.ini").write_text("[pytest]\n")
    return tmp_path


def test_fixture_baseline_and_named_kill(fixture_root: Path) -> None:
    run_witness(fixture_root, TARGET, killed=False)
    apply_mutation(fixture_root, TARGET)
    run_witness(fixture_root, TARGET, killed=True)


@pytest.mark.parametrize("replacement", ["return 1", "return int(1)"])
def test_unchanged_and_surviving_mutations_are_rejected(
    fixture_root: Path, replacement: str
) -> None:
    apply_mutation(fixture_root, replace(TARGET, after=replacement))
    with pytest.raises(HarnessError, match="unexpected exit 0"):
        run_witness(fixture_root, TARGET, killed=True)


@pytest.mark.parametrize(
    "source",
    ["def value():\n    return 3\n", "def value():\n    return 1\n    return 1\n"],
)
def test_stale_and_ambiguous_anchors_are_rejected(
    fixture_root: Path, source: str
) -> None:
    (fixture_root / TARGET.path).write_text(source)
    with pytest.raises(HarnessError, match="anchor must occur exactly once"):
        apply_mutation(fixture_root, TARGET)


def test_wrong_enclosing_symbol_is_rejected(fixture_root: Path) -> None:
    with pytest.raises(HarnessError, match="outside enclosing symbol"):
        apply_mutation(fixture_root, replace(TARGET, symbol="missing"))


@pytest.mark.parametrize(
    "source,error",
    [
        ("raise ImportError('fixture')\n", "unexpected exit 4"),
        (
            "import pytest\n@pytest.fixture(autouse=True)\ndef setup():\n    assert False\ndef test_value():\n    assert False\n",
            "missing or extra test phases",
        ),
        (
            "import pytest\ndef test_value():\n    pytest.skip('fixture')\n",
            "unexpected exit 0",
        ),
        (
            "import pytest\n@pytest.mark.xfail\ndef test_value():\n    assert False\n",
            "unexpected exit 0",
        ),
        (
            "def test_value():\n    raise ValueError('fixture')\n",
            "wrong assertion identity",
        ),
        ("def test_value():\n    assert 2 == 3\n", "wrong assertion identity"),
        (
            "def unrelated():\n    assert False\ndef test_value():\n    unrelated()\n",
            "wrong assertion identity",
        ),
        ("def test_other():\n    assert False\n", "unexpected exit 4"),
    ],
    ids=[
        "import-error",
        "setup-assertion",
        "skip",
        "xfail",
        "runtime-error",
        "wrong-assertion",
        "helper-assertion",
        "no-test",
    ],
)
def test_invalid_failures_are_rejected(
    fixture_root: Path, source: str, error: str
) -> None:
    (fixture_root / "test_fixture.py").write_text(source)
    with pytest.raises(HarnessError, match=error):
        run_witness(fixture_root, TARGET, killed=True)


def test_wrong_node_failure_is_rejected(fixture_root: Path) -> None:
    (fixture_root / "conftest.py").write_text(
        "def pytest_collection_modifyitems(items):\n    items[0]._nodeid = 'test_fixture.py::test_other'\n"
    )
    apply_mutation(fixture_root, TARGET)
    with pytest.raises(HarnessError, match="wrong node"):
        run_witness(fixture_root, TARGET, killed=True)


def test_target_import_failure_is_rejected(fixture_root: Path) -> None:
    (fixture_root / TARGET.path).write_text("raise ImportError('fixture')\n")
    with pytest.raises(HarnessError, match="missing report"):
        run_witness(fixture_root, TARGET, killed=True)


def test_timeout_is_rejected(fixture_root: Path) -> None:
    (fixture_root / "test_fixture.py").write_text(
        "import time\ndef test_value():\n    time.sleep(30)\n"
    )
    with pytest.raises(HarnessError, match="witness timeout"):
        run_witness(fixture_root, TARGET, killed=True, timeout=2)


def test_import_outside_snapshot_is_rejected(fixture_root: Path) -> None:
    mutation = replace(TARGET, path="src/pytest.py")
    with pytest.raises(HarnessError, match="missing report"):
        run_witness(fixture_root, mutation, killed=False)


def test_child_environment_does_not_inherit_secrets_or_selectors(
    fixture_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (
        "ETHEREUM_PROVIDER_URL",
        "PYTEST_ADDOPTS",
        "UPDATE_GOLDEN",
        "HYPOTHESIS_PROFILE",
        "COVERAGE_PROCESS_START",
    ):
        monkeypatch.setenv(name, "fixture")
    environment = child_environment(fixture_root, TARGET, fixture_root / "report.json")
    assert (
        not {
            "ETHEREUM_PROVIDER_URL",
            "PYTEST_ADDOPTS",
            "UPDATE_GOLDEN",
            "COVERAGE_PROCESS_START",
        }
        & environment.keys()
    )
    assert environment["HYPOTHESIS_PROFILE"] == "default"


@pytest.mark.parametrize(
    "change",
    [{"path": "../escape.py"}, {"before": ""}, {"after": "return 1"}, {"witness": ""}],
)
def test_invalid_manifest_is_rejected(tmp_path: Path, change: dict[str, str]) -> None:
    from dataclasses import asdict

    path = tmp_path / "manifest.json"
    path.write_text(json.dumps([asdict(TARGET) | change]))
    with pytest.raises(HarnessError):
        load_corpus(path)


def test_duplicate_ids_are_rejected(tmp_path: Path) -> None:
    from dataclasses import asdict

    path = tmp_path / "manifest.json"
    path.write_text(json.dumps([asdict(TARGET)] * 2))
    with pytest.raises(HarnessError, match="duplicate mutation ID"):
        load_corpus(path)
