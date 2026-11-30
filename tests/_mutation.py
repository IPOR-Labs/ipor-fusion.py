"""Isolated execution and strict failure attribution for source mutations."""

import ast
import asyncio
import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path


class HarnessError(RuntimeError):
    """The experiment did not establish a valid named kill."""


@dataclass(frozen=True)
class Mutation:
    id: str
    path: str
    symbol: str
    before: str
    after: str
    witness: str
    assertion: str

    @property
    def module(self) -> str:
        return self.path.removeprefix("src/").removesuffix(".py").replace("/", ".")


def load_corpus(path: Path) -> list[Mutation]:
    rows = json.loads(path.read_text())
    if not isinstance(rows, list):
        raise HarnessError("corpus must be a list")
    mutants = [Mutation(**row) for row in rows]
    if len({m.id for m in mutants}) != len(mutants):
        raise HarnessError("duplicate mutation ID")
    for m in mutants:
        path = Path(m.path)
        if (
            path.is_absolute()
            or ".." in path.parts
            or not m.path.startswith("src/")
            or path.suffix != ".py"
        ):
            raise HarnessError("invalid target path")
        if (
            not all((m.id, m.symbol, m.before, m.witness, m.assertion))
            or "::" not in m.witness
        ):
            raise HarnessError("incomplete mutation")
        if m.before == m.after:
            raise HarnessError("unchanged mutation")
    return mutants


def apply_mutation(root: Path, mutation: Mutation) -> None:
    path = root / mutation.path
    source = path.read_text()
    if source.count(mutation.before) != 1:
        raise HarnessError("anchor must occur exactly once")
    start = source.index(mutation.before)
    line = source.count("\n", 0, start) + 1
    end_line = line + mutation.before.count("\n")
    symbols = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and node.name == mutation.symbol
    ]
    if mutation.symbol != "<module>" and not any(
        node.lineno <= line and (node.end_lineno or 0) >= end_line for node in symbols
    ):
        raise HarnessError("anchor outside enclosing symbol")
    path.write_text(source.replace(mutation.before, mutation.after, 1))


def snapshot(repository: Path, destination: Path) -> None:
    destination.mkdir()
    for directory in ("src", "tests"):
        shutil.copytree(
            repository / directory,
            destination / directory,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".hypothesis"),
        )
    (destination / "isolated.ini").write_text("[pytest]\n")


def child_environment(root: Path, mutation: Mutation, report: Path) -> dict[str, str]:
    # An allowlist keeps provider credentials, dotenv files, selection switches,
    # golden updates and inherited coverage instrumentation out of the child.
    return {
        "PATH": os.defpath,
        "HOME": str(root),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "PYTHONPATH": os.pathsep.join([str(root / "src"), str(root / "tests")]),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTHON_DOTENV_DISABLED": "1",
        "HYPOTHESIS_PROFILE": "default",
        "MUTATION_MODULE": mutation.module,
        "MUTATION_SOURCE": str(root / mutation.path),
        "MUTATION_REPORT": str(report),
    }


async def _execute(
    root: Path, mutation: Mutation, report: Path, timeout: float
) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-B",
        "-m",
        "pytest",
        "-c",
        "isolated.ini",
        "-p",
        "_mutation_probe",
        "-q",
        mutation.witness,
        cwd=root,
        env=child_environment(root, mutation, report),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError as exc:
        process.kill()
        await process.communicate()
        raise HarnessError("witness timeout") from exc
    return process.returncode if process.returncode is not None else -1, output.decode(
        errors="replace"
    )


def run_witness(
    root: Path, mutation: Mutation, *, killed: bool, timeout: float = 60
) -> None:
    report_path = root / "report.json"
    report_path.unlink(missing_ok=True)
    returncode, output = asyncio.run(_execute(root, mutation, report_path, timeout))
    if not report_path.exists():
        raise HarnessError(f"missing report (exit {returncode})")
    payload = json.loads(report_path.read_text())
    reports = payload["reports"]
    expected_exit = 1 if killed else 0
    if returncode != expected_exit or payload["exit"] != expected_exit:
        raise HarnessError(f"unexpected exit {returncode}: {output[-3000:]}")
    if len(reports) != 3 or {r["phase"] for r in reports} != {
        "setup",
        "call",
        "teardown",
    }:
        raise HarnessError("missing or extra test phases")
    for report in reports:
        if report["node"] != mutation.witness or report["xfail"]:
            raise HarnessError("wrong node or xfail")
        expected = "failed" if killed and report["phase"] == "call" else "passed"
        if report["outcome"] != expected:
            raise HarnessError("unexpected phase outcome")
        if killed and report["phase"] == "call":
            function = mutation.witness.split("::")[-1].split("[")[0]
            if (
                report["exception"] != "AssertionError"
                or report["function"] != function
                or mutation.assertion != report["statement"]
                or Path(report["file"]).resolve()
                != (root / mutation.witness.split("::")[0]).resolve()
            ):
                raise HarnessError("wrong assertion identity")
