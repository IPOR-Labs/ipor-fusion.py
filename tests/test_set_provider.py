"""``set-provider`` / ``config_set_provider``: a node of another chain is refused,
a node that does not answer is saved unchecked, and the URL's API key never
reaches the output."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
import requests
from click.testing import CliRunner

from ipor_fusion.cli import config_store
from ipor_fusion.cli.main import cli
from ipor_fusion.mcp.server import mcp

KEY = "s3cr3t-api-key"
URL = f"https://rpc.example.com/v2/{KEY}"
OLD_URL = "https://old.example.com"


@dataclass
class Node:
    """What the node does with every request, and what was asked of it."""

    answer: Callable[[dict[str, object]], requests.Response]
    posts: int = 0
    timeout: float | None = None


def _http(status: int, body: bytes) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response.url = URL
    response._content = body
    return response


def _rpc(**reply: object) -> Callable[[dict[str, object]], requests.Response]:
    def answer(request: dict[str, object]) -> requests.Response:
        body = {"jsonrpc": "2.0", "id": request["id"], **reply}
        return _http(200, json.dumps(body).encode())

    return answer


def _raising(
    error: type[Exception],
) -> Callable[[dict[str, object]], requests.Response]:
    def answer(request: dict[str, object]) -> requests.Response:
        raise error(f"Max retries exceeded with url: /v2/{KEY} ({URL})")

    return answer


SILENT = {
    "connection": _raising(requests.ConnectionError),
    "timeout": _raising(requests.Timeout),
    "http-401": lambda request: _http(401, b""),
    "http-503": lambda request: _http(503, b""),
    "not-json": lambda request: _http(200, b"<html>"),
    "not-a-quantity": _rpc(result="mainnet"),
    "rpc-error": _rpc(error={"code": -32601, "message": f"no method at {URL}"}),
}


@pytest.fixture(name="config_file")
def _config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "config.json"
    monkeypatch.setattr(config_store, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config_store, "CONFIG_FILE", path)
    # Deliberately not the layout the SDK writes: a rewrite would show.
    path.write_text(json.dumps({"providers": {"1": OLD_URL}}), encoding="utf-8")
    return path


@pytest.fixture(name="node")
def _node(monkeypatch: pytest.MonkeyPatch) -> Node:
    node = Node(_rpc(result="0x1"))

    def post(session, url, *, data, headers, timeout):
        node.posts += 1
        node.timeout = timeout
        return node.answer(json.loads(data))

    monkeypatch.setattr(requests.Session, "post", post)
    return node


def _cli(url: str, chain_id: int | None) -> tuple[bool, str]:
    args = ["config", "set-provider", url]
    if chain_id is not None:
        args += ["--chain-id", str(chain_id)]
    result = CliRunner().invoke(cli, args)
    return result.exit_code == 0, result.output


def _mcp(url: str, chain_id: int | None) -> tuple[bool, str]:
    arguments: dict[str, object] = {"url": url}
    if chain_id is not None:
        arguments["chain_id"] = chain_id
    try:
        answered = asyncio.run(mcp.call_tool("config_set_provider", arguments))
    except Exception as exc:
        return False, str(exc)
    return True, str(answered)


SURFACES = pytest.mark.parametrize("surface", [_cli, _mcp], ids=["cli", "mcp"])


def _saved(config_file: Path) -> dict[str, str]:
    return json.loads(config_file.read_text(encoding="utf-8"))["providers"]


@SURFACES
@pytest.mark.parametrize("chain_id", [1, 8453], ids=["existing", "new"])
def test_a_node_of_another_chain_is_refused(surface, chain_id, node, config_file):
    node.answer = _rpc(result="0xa4b1")
    before = config_file.read_bytes()

    ok, output = surface(URL, chain_id)

    assert not ok
    assert "42161" in output
    assert str(chain_id) in output
    assert KEY not in output
    assert config_file.read_bytes() == before


@SURFACES
def test_a_node_of_the_chain_is_saved(surface, node, config_file):
    ok, output = surface(URL, 1)

    assert ok
    assert "Provider for chain 1 set." in output
    assert "not checked" not in output
    assert KEY not in output
    assert _saved(config_file) == {"1": URL}
    assert node.posts == 1


@SURFACES
@pytest.mark.parametrize("silence", SILENT)
def test_a_silent_node_is_saved_unchecked(surface, silence, node, config_file):
    node.answer = SILENT[silence]

    ok, output = surface(URL, 1)

    assert ok, output
    assert "not checked" in output
    assert KEY not in output
    assert _saved(config_file) == {"1": URL}
    # One short attempt, not the client's five of thirty seconds.
    assert node.posts == 1
    assert node.timeout is not None
    assert node.timeout <= 5


@SURFACES
def test_an_omitted_chain_is_detected(surface, node, config_file):
    node.answer = _rpc(result="0xa4b1")

    ok, output = surface(URL, None)

    assert ok
    assert "Provider for chain 42161 set." in output
    assert KEY not in output
    assert _saved(config_file) == {"1": OLD_URL, "42161": URL}


@SURFACES
@pytest.mark.parametrize("silence", SILENT)
@pytest.mark.parametrize(
    "url", [URL, f"rpc.example.com/v2/{KEY}"], ids=["url", "no-scheme"]
)
def test_a_failed_detection_is_an_error(
    surface, silence, url, node, config_file, monkeypatch
):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    node.answer = SILENT[silence]
    before = config_file.read_bytes()

    ok, output = surface(url, None)

    assert not ok
    assert "give the chain id" in output
    assert KEY not in output
    assert config_file.read_bytes() == before


@SURFACES
def test_a_defect_is_not_read_as_silence(surface, node, config_file):
    node.answer = _raising(RuntimeError)
    before = config_file.read_bytes()

    ok, output = surface(URL, 1)

    assert not ok
    assert KEY not in output
    assert config_file.read_bytes() == before
