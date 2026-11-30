"""``fusion-mcp`` spoken to over stdio, as a client starts it.

Over stdio, stdout is the protocol channel: one stray line (a print, a
warning, a log record routed to stdout) breaks the stream for every client.
The in-process tests call the server object and cannot see that, so this one
starts the real entry point in a child process, offline, and holds every
stdout line to a JSON-RPC 2.0 message answering a request it sent.
"""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path
from typing import IO

from mcp.types import LATEST_PROTOCOL_VERSION

ROOT = Path(__file__).resolve().parent.parent
_ENTRY = "from ipor_fusion.entry_mcp import main; main()"
_SECRET_PREFIXES = ("ETHEREUM_", "ARBITRUM_", "BASE_", "HYPEREVM_", "ETHERSCAN")


def _request(id_: int, method: str, params: dict[str, object]) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params}


_SESSION: list[dict[str, object]] = [
    _request(
        1,
        "initialize",
        {
            "protocolVersion": LATEST_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "stdio-test", "version": "0"},
        },
    ),
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    _request(2, "tools/list", {}),
    _request(3, "tools/call", {"name": "server_info", "arguments": {}}),
    _request(4, "tools/call", {"name": "config_show", "arguments": {}}),
    # No provider is configured, so the tool refuses: the error path must
    # answer on the channel too, not write beside it.
    _request(
        5,
        "tools/call",
        {
            "name": "vault_info",
            "arguments": {
                "vault": "0x43Ee0243eA8CF02f7087d8B16C8D2007CC9c7cA2",
                "chain_id": 1,
            },
        },
    ),
]


def _environment(tmp_path: Path) -> dict[str, str]:
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(_SECRET_PREFIXES)
    }
    return environment | {
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "PYTHONWARNINGS": "always",
        # A print the buffer would hold until exit (and then lose) reaches the
        # channel at once, as it does for a long session that fills the buffer.
        "PYTHONUNBUFFERED": "1",
    }


def _read_line(stream: IO[str], deadline: float) -> str:
    remaining = deadline - time.monotonic()
    assert remaining > 0, "the server did not answer in time"
    ready, _, _ = select.select([stream], [], [], remaining)
    assert ready, "the server did not answer in time"
    return stream.readline()


def _run_session(tmp_path: Path) -> tuple[list[str], int, str]:
    """Send each message and wait for its answer; ``communicate`` then closes stdin.

    Returns every stdout line, the exit code and stderr."""
    deadline = time.monotonic() + 120
    lines: list[str] = []
    with subprocess.Popen(  # noqa: S603 - fixed argv, the test's own interpreter
        [sys.executable, "-c", _ENTRY],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=tmp_path,
        env=_environment(tmp_path),
        text=True,
    ) as process:
        assert process.stdin and process.stdout and process.stderr
        for message in _SESSION:
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
            if "id" not in message:
                continue
            while True:
                line = _read_line(process.stdout, deadline)
                assert line, "stdout closed before the answer"
                lines.append(line)
                if json.loads(line).get("id") == message["id"]:
                    break
        rest, stderr = process.communicate(timeout=max(deadline - time.monotonic(), 1))
        lines += rest.splitlines()
        return lines, process.returncode, stderr


def _responses(lines: list[str]) -> dict[object, dict[str, object]]:
    responses: dict[object, dict[str, object]] = {}
    for line in lines:
        message = json.loads(line)
        assert isinstance(message, dict), line
        assert message.get("jsonrpc") == "2.0", line
        assert "id" in message, f"unsolicited message on stdout: {line}"
        assert message["id"] not in responses, f"answered twice: {line}"
        responses[message["id"]] = message
    return responses


def _result(message: dict[str, object]) -> dict[str, object]:
    result = message.get("result")
    assert isinstance(result, dict), message
    return result


def test_stdout_carries_only_the_protocol(tmp_path: Path):
    lines, returncode, stderr = _run_session(tmp_path)
    assert returncode == 0, stderr[-2000:]

    responses = _responses(lines)

    assert sorted(responses, key=str) == [1, 2, 3, 4, 5]
    results = {id_: _result(message) for id_, message in responses.items()}
    tools = results[2]["tools"]
    assert isinstance(tools, list)
    names = {tool["name"] for tool in tools}
    assert {"server_info", "config_show", "vault_info"} <= names
    assert [results[id_]["isError"] for id_ in (3, 4, 5)] == [False, False, True]
