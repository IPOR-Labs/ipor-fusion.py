"""Structured child-process reports for the named mutation corpus."""

import ast
import importlib
import json
import os
import textwrap
from pathlib import Path

import pytest

_REPORTS: list[dict[str, object]] = []


def pytest_configure(config: pytest.Config) -> None:
    module = importlib.import_module(os.environ["MUTATION_MODULE"])
    expected = Path(os.environ["MUTATION_SOURCE"]).resolve()
    if module.__file__ is None or Path(module.__file__).resolve() != expected:
        raise RuntimeError("mutation target imported outside snapshot")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):
    outcome = yield
    report = outcome.get_result()
    exc = call.excinfo
    _REPORTS.append(
        {
            "node": item.nodeid,
            "phase": report.when,
            "outcome": report.outcome,
            "xfail": hasattr(report, "wasxfail"),
            "exception": exc.type.__name__ if exc else None,
            "function": exc.traceback[-1].name if exc else None,
            "statement": ast.unparse(
                ast.parse(textwrap.dedent(str(exc.traceback[-1].statement)))
            )
            if exc
            else "",
            "file": str(exc.traceback[-1].path) if exc else "",
            "message": str(exc.value) if exc else "",
        }
    )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    Path(os.environ["MUTATION_REPORT"]).write_text(
        json.dumps({"exit": exitstatus, "reports": _REPORTS})
    )
