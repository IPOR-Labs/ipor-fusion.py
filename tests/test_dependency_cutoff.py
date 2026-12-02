"""The 14-day dependency cutoff, exercised by uv against a local package index.

``[tool.uv] exclude-newer`` is copied from this repository's pyproject.toml into
a throwaway project whose only index is served from this process, with every
artifact's upload time chosen by the test. uv must lock an aged artifact,
refuse a fresh one and one without an upload time, and keep an existing lock
valid as more versions age in. Each case also runs without the setting, so a
rejection is shown to come from the cutoff rather than from the fixture index.

The release workflows install uv themselves; one pinned version serves them
all, so the cutoff is parsed the same way in CI, in the stable release
container and in the dev build.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import tomllib
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from _user_dirs import outer_environment

ROOT = Path(__file__).resolve().parent.parent
_PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())
CUTOFF: str | None = _PYPROJECT["tool"].get("uv", {}).get("exclude-newer")

_NOW = datetime.now(UTC)
AGED = _NOW - timedelta(days=30)
# One day inside the 14-day window, so a shorter cutoff admits it.
FRESH = _NOW - timedelta(days=13)


@dataclass(frozen=True)
class Artifact:
    name: str
    version: str
    uploaded: datetime | None


# A fixed member time keeps each wheel's bytes, and so its hash, stable.
_ZIP_TIME = (2020, 1, 1, 0, 0, 0)


def _wheel(name: str, version: str) -> tuple[str, bytes]:
    filename = f"{name}-{version}-py3-none-any.whl"
    dist_info = f"{name}-{version}.dist-info"
    files = {
        f"{name}/__init__.py": b"",
        f"{dist_info}/METADATA": (
            f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
        ).encode(),
        f"{dist_info}/WHEEL": (
            b"Wheel-Version: 1.0\nGenerator: fixture\nRoot-Is-Purelib: true\n"
            b"Tag: py3-none-any\n"
        ),
    }
    record = []
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, content in files.items():
            archive.writestr(zipfile.ZipInfo(path, _ZIP_TIME), content)
            digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest())
            record.append(
                f"{path},sha256={digest.rstrip(b'=').decode()},{len(content)}"
            )
        record.append(f"{dist_info}/RECORD,,")
        archive.writestr(
            zipfile.ZipInfo(f"{dist_info}/RECORD", _ZIP_TIME), "\n".join(record) + "\n"
        )
    return filename, buffer.getvalue()


class _Index:
    """A PEP 691 JSON simple index; each file carries the PEP 700 upload time."""

    def __init__(self) -> None:
        self.artifacts: list[Artifact] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/simple/"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _project_page(self, name: str) -> bytes | None:
        files = []
        for artifact in self.artifacts:
            if artifact.name != name:
                continue
            filename, content = _wheel(artifact.name, artifact.version)
            entry: dict[str, object] = {
                "filename": filename,
                "url": f"/files/{filename}",
                "hashes": {"sha256": hashlib.sha256(content).hexdigest()},
            }
            if artifact.uploaded is not None:
                entry["upload-time"] = artifact.uploaded.strftime(
                    "%Y-%m-%dT%H:%M:%S.%fZ"
                )
            files.append(entry)
        if not files:
            return None
        versions = sorted({a.version for a in self.artifacts if a.name == name})
        page = {
            "meta": {"api-version": "1.1"},
            "name": name,
            "versions": versions,
            "files": files,
        }
        return json.dumps(page).encode()

    def _file(self, filename: str) -> bytes | None:
        for artifact in self.artifacts:
            wheel_name, content = _wheel(artifact.name, artifact.version)
            if wheel_name == filename:
                return content
        return None

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        index = self

        class Handler(BaseHTTPRequestHandler):
            def do_HEAD(self) -> None:
                self._respond(send_body=False)

            def do_GET(self) -> None:
                self._respond(send_body=True)

            def _respond(self, *, send_body: bool) -> None:
                if match := re.fullmatch(r"/simple/([^/]+)/", self.path):
                    body = index._project_page(match.group(1))
                    content_type = "application/vnd.pypi.simple.v1+json"
                elif match := re.fullmatch(r"/files/([^/]+)", self.path):
                    body = index._file(match.group(1))
                    content_type = "application/octet-stream"
                else:
                    body = None
                    content_type = "text/plain"
                if body is None:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if send_body:
                    self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                pass

        return Handler


def test_a_fixture_wheel_keeps_the_bytes_its_hash_was_advertised_for(
    monkeypatch: pytest.MonkeyPatch,
):
    # The index hashes a wheel for its page and builds it again for the
    # download; a ZIP member stamped with the wall clock would differ.
    # The local clock is set, not advanced: an hour later can read the same
    # local time across a daylight-saving fold.
    def build_at(local: tuple[int, int, int, int, int, int]) -> bytes:
        clock = time.struct_time((*local, 0, 1, -1))
        monkeypatch.setattr(time, "localtime", lambda *_: clock)
        return _wheel("aged", "1.0")[1]

    advertised = build_at((2021, 3, 4, 5, 6, 8))
    assert build_at((2022, 9, 10, 11, 12, 14)) == advertised


@pytest.fixture
def index() -> Iterator[_Index]:
    served = _Index()
    served.artifacts = [
        Artifact("aged", "1.0", AGED),
        Artifact("fresh", "1.0", FRESH),
        Artifact("undated", "1.0", None),
        Artifact("aging", "1.0", AGED),
        Artifact("aging", "2.0", FRESH),
    ]
    yield served
    served.close()


def _uv() -> str:
    # `uv run` exports the binary it runs under as UV.
    found = os.environ.get("UV")
    if not found:
        pytest.fail("run the suite through `uv run pytest`: UV is not set")
    return found


class _Project:
    def __init__(self, root: Path, index: _Index, tmp: Path) -> None:
        self.root = root
        self.index = index
        # uv finds its installed interpreters under the user's own home.
        self.env = {
            name: value
            for name, value in outer_environment(os.environ).items()
            if not name.startswith("UV_")
        }
        self.env |= {
            "UV_CACHE_DIR": str(tmp / "cache"),
            "UV_PYTHON_DOWNLOADS": "never",
            "XDG_CONFIG_HOME": str(tmp / "config"),
            "NO_PROXY": "127.0.0.1",
        }

    def write(self, dependency: str, *, cutoff: bool) -> None:
        settings = f'exclude-newer = "{CUTOFF}"\n' if cutoff and CUTOFF else ""
        (self.root / "pyproject.toml").write_text(
            "[project]\n"
            'name = "cutoff-fixture"\n'
            'version = "0"\n'
            'requires-python = ">=3.11"\n'
            f'dependencies = ["{dependency}"]\n'
            "\n[tool.uv]\n"
            f"{settings}"
            "\n[[tool.uv.index]]\n"
            'name = "fixture"\n'
            f'url = "{self.index.url}"\n'
            "default = true\n"
        )

    def lock(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - the uv binary running this suite
            [_uv(), "lock", "--python", sys.executable, *args],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    def locked(self) -> dict[str, str]:
        lock = tomllib.loads((self.root / "uv.lock").read_text())
        return {
            package["name"]: package["version"]
            for package in lock["package"]
            if package["name"] != "cutoff-fixture"
        }


@pytest.fixture
def project(tmp_path: Path, index: _Index) -> _Project:
    root = tmp_path / "project"
    root.mkdir()
    return _Project(root, index, tmp_path)


def test_the_repository_sets_a_rolling_fourteen_day_cutoff():
    assert CUTOFF == "14 days"


@pytest.mark.parametrize(("dependency", "version"), [("aged", "1.0"), ("aging", "1.0")])
def test_the_cutoff_locks_artifacts_older_than_it(
    project: _Project, dependency: str, version: str
):
    project.write(dependency, cutoff=True)
    result = project.lock()
    assert result.returncode == 0, result.stderr
    assert project.locked() == {dependency: version}


@pytest.mark.parametrize("dependency", ["fresh", "undated"])
def test_the_cutoff_refuses_a_fresh_or_undated_artifact(
    project: _Project, dependency: str
):
    project.write(dependency, cutoff=True)
    result = project.lock()
    assert result.returncode != 0
    assert f"no versions of {dependency}" in result.stderr
    assert f"`{dependency}` was filtered by `exclude-newer`" in result.stderr


@pytest.mark.parametrize(
    ("dependency", "version"),
    [("fresh", "1.0"), ("undated", "1.0"), ("aging", "2.0")],
)
def test_without_the_cutoff_the_same_index_resolves_the_newest(
    project: _Project, dependency: str, version: str
):
    project.write(dependency, cutoff=False)
    result = project.lock()
    assert result.returncode == 0, result.stderr
    assert project.locked() == {dependency: version}


def test_a_lock_stays_valid_as_newer_versions_age_in(project: _Project):
    project.write("aging", cutoff=True)
    assert project.lock().returncode == 0
    before = (project.root / "uv.lock").read_text()
    project.index.artifacts.append(Artifact("aging", "1.5", AGED))

    result = project.lock("--check")

    assert result.returncode == 0, result.stderr
    assert (project.root / "uv.lock").read_text() == before


def test_adding_the_cutoff_invalidates_a_lock_made_without_it(project: _Project):
    project.write("aging", cutoff=False)
    assert project.lock().returncode == 0
    project.write("aging", cutoff=True)

    result = project.lock("--check")

    assert result.returncode != 0
    assert "exclude newer" in result.stderr


def _setup_uv_versions() -> list[str]:
    versions = []
    for workflow in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        text = workflow.read_text()
        for match in re.finditer(
            r"uses: astral-sh/setup-uv@.*\n((?:\s{8,}.*\n)*)", text
        ):
            found = re.search(r'^\s+version: "([^"]+)"$', match.group(1), re.MULTILINE)
            versions.append(found.group(1) if found else f"{workflow.name}: unpinned")
    return versions


def test_every_workflow_and_the_release_container_pin_one_uv():
    container = re.findall(
        r"pip install uv==(\S+)",
        _PYPROJECT["tool"]["semantic_release"]["build_command"],
    )
    versions = set(_setup_uv_versions()) | set(container)
    assert len(container) == 1
    assert len(versions) == 1, versions
    assert re.fullmatch(r"\d+\.\d+\.\d+", versions.pop())


def test_every_workflow_uvx_applies_the_cutoff():
    # uvx resolves outside the project, so [tool.uv] does not reach it.
    calls = [
        line.strip()
        for workflow in sorted((ROOT / ".github" / "workflows").glob("*.yml"))
        for line in workflow.read_text().splitlines()
        if re.search(r"\buvx\b", line) and not line.strip().startswith("#")
    ]
    assert calls
    assert [
        call for call in calls if f'uvx --exclude-newer "{CUTOFF}" ' not in call
    ] == []
