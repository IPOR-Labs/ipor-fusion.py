"""The checkers' configuration as reviewed: loosening it is a visible change here.

A rule dropped from ruff's selection, a pyright diagnostic switched off, a
narrower coverage source, a lower ``fail_under``, a shorter dependency cutoff,
a new checker config file that would take precedence, or a new file-level
pyright directive each fail these tests. Tightening fails them too, and is recorded by updating the
snapshot in the same change. This catches an accidental weakening; it cannot
stop a change that edits the configuration and the snapshot together.
"""

from __future__ import annotations

import configparser
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

_STRICT_ENV = {
    "reportArgumentType": "error",
    "reportMissingTypeArgument": "error",
    "reportUnknownParameterType": "error",
}

REVIEWED_TOOL = {
    "ruff": {
        "line-length": 88,
        "target-version": "py311",
        "lint": {
            "select": [
                "E",
                "F",
                "W",
                "I",
                "B",
                "UP",
                "S",
                "C901",
                "PLR0911",
                "PLR0912",
                "PLR0913",
                "PLR0915",
                "RUF100",
                "PGH003",
                "PGH004",
            ],
            "ignore": ["E501"],
            "per-file-ignores": {"tests/**": ["S101"], "examples/**": ["S101"]},
            "pylint": {
                "max-args": 15,
                "max-branches": 27,
                "max-returns": 11,
                "max-statements": 100,
            },
            "mccabe": {"max-complexity": 10},
        },
    },
    "pyright": {
        "include": ["src", "tests", "examples", "scripts"],
        "pythonVersion": "3.11",
        "typeCheckingMode": "basic",
        "venvPath": ".",
        "venv": ".venv",
        "reportPrivateImportUsage": False,
        "reportTypedDictNotRequiredAccess": False,
        "reportUnnecessaryTypeIgnoreComment": "error",
        "reportArgumentType": False,
        "executionEnvironments": [
            {"root": "src", **_STRICT_ENV},
            {"root": "examples", **_STRICT_ENV},
            {"root": "scripts", **_STRICT_ENV},
            {
                "root": "tests/typed_client",
                "reportArgumentType": "error",
                "reportUnnecessaryTypeIgnoreComment": "error",
                "reportTypedDictNotRequiredAccess": "error",
                "reportMissingTypeArgument": "error",
                "reportUnknownParameterType": "error",
            },
        ],
    },
    "coverage": {
        "run": {"source": ["src/ipor_fusion"], "data_file": ".coverage_data/.coverage"},
        "report": {"show_missing": True, "fail_under": 98},
    },
    "uv": {"exclude-newer": "14 days"},
}

REVIEWED_PYTEST = {
    "addopts": (
        "--strict-markers --cov=src/ipor_fusion --cov-report=term-missing"
        " --cov-report=xml:coverage.xml"
    ),
    "testpaths": "tests",
    "xfail_strict": "true",
    "markers": ["sdk", "cli", "mcp", "examples"],
}

# Files that switch pyright diagnostics off for the whole file, and every
# directive each one carries.
REVIEWED_FILE_DIRECTIVES = {
    "tests/test_cli_lending_health.py": (
        "reportOperatorIssue=false, reportOptionalOperand=false",
    ),
    "tests/test_cli_market_morpho_blue.py": ("reportAttributeAccessIssue=false",),
    "tests/test_revert_decoding.py": ("reportOperatorIssue=false",),
    "tests/test_web3_context.py": ("reportAttributeAccessIssue=false",),
}

# Files a checker reads its configuration from. Only the two reviewed ones may
# exist: anywhere else (pytest.toml beside pytest.ini, a tests/pytest.ini, a
# nested ruff.toml) one would take precedence over them for some files.
_CHECKER_CONFIGS = {
    "pyproject.toml",
    "pytest.ini",
    "pytest.toml",
    ".pytest.toml",
    "tox.ini",
    "setup.cfg",
    "ruff.toml",
    ".ruff.toml",
    "pyrightconfig.json",
    ".coveragerc",
    "uv.toml",
}
_REVIEWED_CONFIGS = {"pyproject.toml", "pytest.ini"}
_PYRIGHT_ROOTS = ("src", "tests", "examples", "scripts")
_FILE_DIRECTIVE = re.compile(r"^#\s*pyright:\s*(?!ignore\b)(.+)$", re.MULTILINE)


def _tool_tables(pyproject: Path) -> dict[str, object]:
    tool = tomllib.loads(pyproject.read_text())["tool"]
    return {name: tool.get(name) for name in REVIEWED_TOOL}


def _pytest_options(ini: Path) -> dict[str, object]:
    parser = configparser.ConfigParser()
    parser.read(ini)
    raw = dict(parser["pytest"])
    markers = raw.pop("markers", "")
    raw.pop("log_cli", None)
    raw.pop("log_cli_level", None)
    return {
        **raw,
        "markers": [
            line.split(":", 1)[0].strip()
            for line in markers.splitlines()
            if line.strip()
        ],
    }


def _skipped(relative: Path) -> bool:
    """Tool state and local checkouts (dot directories, installed packages)."""
    return any(
        part.startswith(".") or part in {"node_modules", "__pycache__"}
        for part in relative.parts[:-1]
    )


def _repo_files(root: Path) -> list[Path]:
    return [
        path
        for path in root.rglob("*")
        if path.is_file() and not _skipped(path.relative_to(root))
    ]


def _file_directives(root: Path) -> dict[str, tuple[str, ...]]:
    directives: dict[str, tuple[str, ...]] = {}
    for top in _PYRIGHT_ROOTS:
        for path in sorted((root / top).rglob("*.py*")):
            if path.suffix not in {".py", ".pyi"} or _skipped(path.relative_to(root)):
                continue
            found = _FILE_DIRECTIVE.findall(path.read_text(errors="replace"))
            if found:
                key = str(path.relative_to(root))
                directives[key] = tuple(item.strip() for item in found)
    return directives


def config_drift(root: Path) -> list[str]:
    """Each way the configuration under ``root`` differs from the reviewed one."""
    drift = []
    tables = _tool_tables(root / "pyproject.toml")
    for name, reviewed in REVIEWED_TOOL.items():
        if tables[name] != reviewed:
            drift.append(f"[tool.{name}] differs from the reviewed table")
    if _pytest_options(root / "pytest.ini") != REVIEWED_PYTEST:
        drift.append("pytest.ini differs from the reviewed options")
    drift += [
        f"{relative} is a checker config besides the reviewed ones"
        for path in _repo_files(root)
        if path.name in _CHECKER_CONFIGS
        and str(relative := path.relative_to(root)) not in _REVIEWED_CONFIGS
    ]
    directives = _file_directives(root)
    if directives != REVIEWED_FILE_DIRECTIVES:
        drift.append(f"file-level pyright directives differ: {directives}")
    return drift


def test_the_configuration_is_the_reviewed_one():
    assert config_drift(ROOT) == []


@pytest.fixture
def fixture_repo(tmp_path: Path) -> Path:
    """A minimal tree carrying exactly the reviewed configuration."""
    (tmp_path / "pyproject.toml").write_text((ROOT / "pyproject.toml").read_text())
    (tmp_path / "pytest.ini").write_text((ROOT / "pytest.ini").read_text())
    for name, directives in REVIEWED_FILE_DIRECTIVES.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"# pyright: {item}\n" for item in directives))
    assert config_drift(tmp_path) == []
    return tmp_path


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new))


@pytest.mark.parametrize(
    ("file", "old", "new", "expected"),
    [
        ("pyproject.toml", '"UP", "S", ', '"UP", ', "[tool.ruff]"),
        (
            "pyproject.toml",
            'ignore = ["E501"]',
            'ignore = ["E501", "B"]',
            "[tool.ruff]",
        ),
        ("pyproject.toml", "max-complexity = 10", "max-complexity = 30", "[tool.ruff]"),
        (
            "pyproject.toml",
            'typeCheckingMode = "basic"',
            'typeCheckingMode = "off"',
            "[tool.pyright]",
        ),
        (
            "pyproject.toml",
            'reportUnnecessaryTypeIgnoreComment = "error"\n',
            "",
            "[tool.pyright]",
        ),
        ("pyproject.toml", "fail_under = 98", "fail_under = 90", "[tool.coverage]"),
        (
            "pyproject.toml",
            'source = ["src/ipor_fusion"]',
            'source = ["src/ipor_fusion/core"]',
            "[tool.coverage]",
        ),
        (
            "pyproject.toml",
            'exclude-newer = "14 days"',
            'exclude-newer = "1 day"',
            "[tool.uv]",
        ),
        ("pytest.ini", "xfail_strict = true\n", "", "pytest.ini"),
        ("pytest.ini", "--strict-markers ", "", "pytest.ini"),
    ],
)
def test_a_loosened_setting_is_drift(
    fixture_repo: Path, file: str, old: str, new: str, expected: str
):
    _replace(fixture_repo / file, old, new)
    assert [line for line in config_drift(fixture_repo) if expected in line]


@pytest.mark.parametrize(
    "relative",
    [
        str(Path(directory, name))
        for directory in ("", "tests")
        for name in sorted(_CHECKER_CONFIGS)
        if str(Path(directory, name)) not in _REVIEWED_CONFIGS
    ],
)
def test_another_checker_config_is_drift(fixture_repo: Path, relative: str):
    (fixture_repo / relative).parent.mkdir(exist_ok=True)
    (fixture_repo / relative).write_text("")
    assert config_drift(fixture_repo) == [
        f"{relative} is a checker config besides the reviewed ones"
    ]


def test_a_directive_before_a_reviewed_one_is_drift(fixture_repo: Path):
    path = fixture_repo / "tests" / "test_revert_decoding.py"
    path.write_text(
        "# pyright: reportUnnecessaryTypeIgnoreComment=false\n" + path.read_text()
    )
    drift = config_drift(fixture_repo)
    assert len(drift) == 1
    assert "reportUnnecessaryTypeIgnoreComment=false" in drift[0]


def test_a_new_file_level_directive_is_drift(fixture_repo: Path):
    (fixture_repo / "src").mkdir()
    (fixture_repo / "src" / "module.py").write_text(
        '"""Doc."""\n# pyright: basic\nx = 1  # pyright: ignore[reportFoo]\n'
    )
    drift = config_drift(fixture_repo)
    assert len(drift) == 1
    assert "'src/module.py': ('basic',)" in drift[0]


def test_a_directive_in_a_stub_is_drift(fixture_repo: Path):
    (fixture_repo / "src").mkdir()
    (fixture_repo / "src" / "probe.pyi").write_text(
        "# pyright: reportUnnecessaryTypeIgnoreComment=false\nx: int\n"
    )
    drift = config_drift(fixture_repo)
    assert len(drift) == 1
    assert "src/probe.pyi" in drift[0]
