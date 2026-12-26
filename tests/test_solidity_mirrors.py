"""Drift check for the Python mirrors of the ipor-fusion Solidity libraries.

``IporFusionMarkets`` and ``Roles`` mirror ``IporFusionMarkets.sol`` and
``Roles.sol`` in ``IPOR-Labs/ipor-fusion/contracts/libraries/``. These tests
fetch both files at a pinned upstream commit and fail on any missing, extra,
or renumbered constant. Sync the mirrors and bump ``IPOR_FUSION_REF`` in the
same change.
"""

from __future__ import annotations

import re
import socket
import threading
from collections.abc import Iterator
from functools import cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests
from _live import unavailable
from eth_utils import function_signature_to_4byte_selector
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from ipor_fusion.config.roles import Roles
from ipor_fusion.core.external_state_executor import ExternalStateExecutor
from ipor_fusion.fuses import ExternalStateOperationFuse
from ipor_fusion.market_ids import IporFusionMarkets

# IPOR-Labs/ipor-fusion main as of 2026-11-19 (sync of the 3sigma audit fixes)
IPOR_FUSION_REF = "e0dbbdeb9668862fd2463731c0cd343cec3521ba"

_RAW_URL = "https://raw.githubusercontent.com/IPOR-Labs/ipor-fusion/{ref}/{path}"
_LIBRARIES = "contracts/libraries"
_EXECUTOR_SOL = "contracts/fuses/external_state/ExternalStateExecutor.sol"
_OPERATION_FUSE_SOL = "contracts/fuses/external_state/ExternalStateOperationFuse.sol"
# Encoding ignores the target address; any non-zero one will do.
_ANY_ADDRESS = "0x1111111111111111111111111111111111111111"
_CONSTANT_RE = re.compile(
    r"uint(?:256|64)\s+public\s+constant\s+(?P<name>\w+)\s*=\s*(?P<value>[^;]+);"
)
_TYPE_MAX_RE = re.compile(r"type\(uint(?P<bits>\d+)\)\.max(?:\s*-\s*(?P<offset>\d+))?")
# Stripped before a declaration is parsed. A trailing `// note` otherwise
# becomes a member named `//`, and a `)` or `}` inside a comment truncates the
# body the search captures -- both surface as SDK drift that does not exist.
_COMMENT_RE = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)


def _parse_solidity_int(value: str) -> int:
    value = value.strip()
    match = _TYPE_MAX_RE.fullmatch(value)
    if match:
        return 2 ** int(match.group("bits")) - 1 - int(match.group("offset") or 0)
    return int(value.replace("_", ""))


# GitHub answers single requests with a 5xx for minutes at a time while others
# succeed. A lost connection gets one retry and a TLS error none, so a machine
# without network skips at once. At most five requests, with 14 s between them:
# Retry-After is ignored, since it could name any wait.
_RETRY = Retry(
    total=4,
    connect=1,
    read=1,
    status=4,
    other=0,
    status_forcelist=(429, 500, 502, 503, 504),
    backoff_factor=1,
    raise_on_status=False,
    respect_retry_after_header=False,
)


def _get(url: str) -> requests.Response:
    with requests.Session() as session:
        session.mount(url, HTTPAdapter(max_retries=_RETRY))
        return session.get(url, timeout=15)


@cache
def _solidity_source(path: str, ref: str = IPOR_FUSION_REF) -> str:
    """The contract at `path` (repo-relative), at the pinned upstream commit
    (or ``ref``).

    Cached so gates reading the same file share one fetch; `cache` stores
    nothing on a raising path, so a transient failure still re-tries."""
    url = _RAW_URL.format(ref=ref, path=path)
    try:
        resp = _get(url)
    except requests.RequestException as exc:
        unavailable("GITHUB", f"cannot fetch {path} from GitHub: {type(exc).__name__}")
    if resp.status_code == 404:
        pytest.fail(f"{url} not found — wrong pinned ref or moved file")
    if resp.status_code != 200:
        unavailable("GITHUB", f"GitHub returned HTTP {resp.status_code} for {path}")
    return resp.text


def _solidity_constants(file_name: str) -> dict[str, int]:
    source = _solidity_source(f"{_LIBRARIES}/{file_name}")
    constants = {
        match.group("name"): _parse_solidity_int(match.group("value"))
        for match in _CONSTANT_RE.finditer(source)
    }
    # guard against a silent format change defanging the regex
    assert len(constants) > 20, f"parsed only {len(constants)} constants"
    return constants


# Constants the SDK carries ahead of the pinned public contracts (sourced from
# a live deployment or a contracts feature branch). Each must be ABSENT
# upstream at the pinned ref; once it lands, drop it here and bump
# IPOR_FUSION_REF in the same change.
_AHEAD_OF_UPSTREAM: dict[str, int] = {"HYPERLEND": 63}


def _member_words(body: str) -> list[list[str]]:
    """The words of each member of a declaration body, members split on `,` or
    `;`; a member's type is its first word. Empty fragments are skipped."""
    return [
        words for fragment in re.split(r"[,;]", body) if (words := fragment.split())
    ]


def _declared_types(source: str, header: str, terminator: str) -> tuple[str, ...]:
    """The ABI types of a `struct` or `event` body, in declaration order.

    Members are split on their own separators rather than on line ends: the
    sibling `BalanceConfirmed` in this same contract puts every parameter on
    one line, so anchoring per line would parse it as empty.

    Comments are stripped first, so upstream prose neither invents a member nor
    truncates the body at a terminator quoted inside it.

    `indexed` is rejected rather than handled. An indexed parameter belongs in
    the topic0 preimage but NOT in the data `decode()` list, so one type tuple
    could no longer serve both uses -- a split this gate should force someone
    to make deliberately, not absorb silently."""
    body = re.search(
        rf"{re.escape(header)}\s*(?P<body>[^{terminator}]*){re.escape(terminator)}",
        _COMMENT_RE.sub("", source),
    )
    assert body, f"{header!r} not found — the declaration moved or was renamed"
    members = _member_words(body.group("body"))
    for words in members:
        assert "indexed" not in words, (
            f"{header!r} declares an indexed parameter ({' '.join(words)!r}); "
            "the topic0 preimage and the data decode now need separate tuples"
        )
    assert members, f"parsed no members out of {header!r}"
    return tuple(words[0] for words in members)


def test_declared_types_ignores_comments():
    # Needs no network: the hazard is upstream prose, not upstream drift. Both
    # samples carry a terminator inside a comment, which is the case that
    # truncates the captured body rather than merely adding a phantom member.
    struct = """
        struct PendingProposal {
            uint256 value; // underlying units, not shares }
            address proposer;
            /* stamped by proposeBalance */
            uint64 proposedAt;
            uint256 nonce;
        }
    """
    event = """
        event BalanceProposed(
            address balanceAccount, // the account (not the executor)
            uint256 newValue
        );
    """

    assert _declared_types(struct, "struct PendingProposal {", "}") == (
        "uint256",
        "address",
        "uint64",
        "uint256",
    )
    assert _declared_types(event, "event BalanceProposed(", ")") == (
        "address",
        "uint256",
    )


def test_balance_proposed_event_mirrors_the_contract():
    # Guards the topic0 preimage AND the payload decode, which are the same
    # tuple. Asserting them against each other would prove nothing.
    source = _solidity_source(_EXECUTOR_SOL)

    assert (
        _declared_types(source, "event BalanceProposed(", ")")
        == ExternalStateExecutor._BALANCE_PROPOSED_TYPES
    )


def test_pending_proposal_struct_mirrors_the_contract():
    # The auto-getter returns these in declaration order; a swapped pair of
    # same-width fields would decode into plausible garbage.
    source = _solidity_source(_EXECUTOR_SOL)

    assert (
        _declared_types(source, "struct PendingProposal {", "}")
        == ExternalStateExecutor._PENDING_PROPOSAL_TYPES
    )


def _declared_signature(source: str, function: str) -> str:
    """The canonical signature of `function`, built from its declaration in
    `source`, so a test compares the SDK's selector with the contract's rather
    than with the SDK's own signature string.

    Each parameter contributes its first word, which is its type for the
    elementary types these gates cover; a struct parameter would need its tuple
    spelled out and makes the selector comparison fail rather than pass. The
    declaration must be unique -- an overload leaves the selector ambiguous."""
    declarations = re.findall(
        rf"\bfunction\s+{re.escape(function)}\s*\(([^)]*)\)",
        _COMMENT_RE.sub("", source),
    )
    assert len(declarations) == 1, (
        f"expected one declaration of {function!r}, found {len(declarations)}"
    )
    types = [words[0] for words in _member_words(declarations[0])]
    return f"{function}({','.join(types)})"


def test_declared_signature_ignores_comments():
    source = """
        // function createExecutor(uint256 legacy) external;
        function proposeBalance(
            address balanceAccount_, // the account, not the executor )
            uint256 newValue_
        ) external;
        /* function syncSubstrates(bool) */
        function syncSubstrates() external override {}
        function deposit(uint256 amount) external;
        function deposit(uint256 amount, address to) external;
    """

    assert (
        _declared_signature(source, "proposeBalance")
        == "proposeBalance(address,uint256)"
    )
    assert _declared_signature(source, "syncSubstrates") == "syncSubstrates()"
    with pytest.raises(AssertionError, match="found 0"):
        _declared_signature(source, "createExecutor")
    with pytest.raises(AssertionError, match="found 2"):
        _declared_signature(source, "deposit")


@pytest.mark.parametrize(
    ("path", "function", "calldata"),
    [
        pytest.param(
            _OPERATION_FUSE_SOL,
            "createExecutor",
            ExternalStateOperationFuse(_ANY_ADDRESS).create_executor().data,
            id="createExecutor",
        ),
        pytest.param(
            _EXECUTOR_SOL,
            "syncSubstrates",
            ExternalStateExecutor(_ANY_ADDRESS).sync_substrates().data,
            id="syncSubstrates",
        ),
    ],
)
def test_no_argument_calldata_matches_the_contract(path, function, calldata):
    # Whole-calldata equality: a parameter added upstream changes the selector,
    # and any argument the SDK encoded would trail it.
    signature = _declared_signature(_solidity_source(path), function)

    assert calldata == function_signature_to_4byte_selector(signature)


def test_market_ids_mirror_ipor_fusion_markets_sol():
    solidity = _solidity_constants("IporFusionMarkets.sol")
    python = {
        name: value
        for name in dir(IporFusionMarkets)
        if not name.startswith("_")
        and isinstance(value := getattr(IporFusionMarkets, name), int)
    }
    for name, value in _AHEAD_OF_UPSTREAM.items():
        assert python.pop(name) == value
        assert name not in solidity, f"{name} landed upstream: drop the allowlist"
        assert value not in solidity.values(), f"id {value} is taken upstream"
    assert python == solidity


def test_roles_mirror_roles_sol():
    solidity = _solidity_constants("Roles.sol")
    python = {role.name: role.value for role in Roles}
    assert python == solidity


class _ScriptedGitHub:
    """A local server that answers with ``statuses`` in turn, the last one
    repeated, and counts the requests."""

    def __init__(self) -> None:
        self.statuses: list[int] = []
        self.requests = 0
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self.server.server_port}/{{ref}}/{{path}}"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        script = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                at = min(script.requests, len(script.statuses) - 1)
                script.requests += 1
                body = b"contract source"
                self.send_response(script.statuses[at])
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Retry-After", "3600")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                pass

        return Handler


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Iterator[_ScriptedGitHub]:
    script = _ScriptedGitHub()
    thread = threading.Thread(target=script.server.serve_forever, args=(0.01,))
    thread.start()
    monkeypatch.setattr(f"{__name__}._RAW_URL", script.url)
    yield script
    script.server.shutdown()
    thread.join()
    script.server.server_close()


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The waits between the requests, not slept, of a run that requires
    GitHub and reaches the loopback directly."""
    monkeypatch.setenv("IPOR_FUSION_REQUIRE_LIVE", "GITHUB")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    slept: list[float] = []
    monkeypatch.setattr("urllib3.util.retry.time.sleep", slept.append)
    return slept


_fetch_uncached = _solidity_source.__wrapped__


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_a_transient_answer_is_retried(github, waits, status):
    github.statuses = [status, status, 200]
    assert _fetch_uncached("Any.sol") == "contract source"
    assert github.requests == 3
    assert waits == [2]


def test_a_lasting_outage_still_fails_a_run_that_requires_the_source(github, waits):
    github.statuses = [503]
    with pytest.raises(pytest.fail.Exception, match="GitHub returned HTTP 503"):
        _fetch_uncached("Any.sol")
    assert github.requests == 5
    assert waits == [2, 4, 8]


def test_a_missing_file_fails_without_a_retry(github, waits):
    github.statuses = [404]
    with pytest.raises(pytest.fail.Exception, match="wrong pinned ref or moved"):
        _fetch_uncached("Any.sol")
    assert (github.requests, waits) == (1, [])


def _retries(caplog: pytest.LogCaptureFixture) -> int:
    return sum("Retrying" in message for message in caplog.messages)


def test_a_lost_connection_is_retried_once_without_waiting(monkeypatch, caplog, waits):
    # Bound but not listening: the port refuses, and nothing else can take it.
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
        monkeypatch.setattr(
            f"{__name__}._RAW_URL", f"http://127.0.0.1:{port}/{{ref}}/{{path}}"
        )
        with pytest.raises(pytest.fail.Exception, match="ConnectionError"):
            _fetch_uncached("Any.sol")
    assert (_retries(caplog), waits) == (1, [])


def test_a_tls_error_is_not_retried(monkeypatch, caplog, github, waits):
    # The server speaks plain HTTP.
    url = github.url.replace("http:", "https:")
    monkeypatch.setattr(f"{__name__}._RAW_URL", url)
    with pytest.raises(pytest.fail.Exception, match="SSLError"):
        _fetch_uncached("Any.sol")
    assert (_retries(caplog), waits) == (0, [])
