"""The pauses between the repeats of a failed read: spread at random, and
lengthened by what a ``Retry-After`` header asks for, within a cap. No test
here sleeps: `rpc` gets a `time` that records and a `random` that is told what
to draw."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from types import SimpleNamespace

import pytest
import requests
from hypothesis import example, given
from hypothesis import strategies as st
from test_rpc_client import READS, _Node, _serving

from ipor_fusion.core import rpc
from ipor_fusion.core.rpc import RpcClient

NOW = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)
CAP = 5.0
STEPS = [0.125, 0.25, 0.5, 1.0]


@pytest.fixture
def pauses(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The pauses `rpc` takes, none of them slept."""
    taken: list[float] = []
    monkeypatch.setattr(rpc, "time", SimpleNamespace(sleep=taken.append))
    return taken


def _draw(monkeypatch: pytest.MonkeyPatch, *shares: float) -> None:
    """Each draw lands the next of ``shares`` of the way through its range,
    and they come round again."""
    upcoming = itertools.cycle(shares)
    uniform = lambda low, high: low + (high - low) * next(upcoming)  # noqa: E731
    monkeypatch.setattr(rpc, "random", SimpleNamespace(uniform=uniform))


# ── The pause ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("share", "factor"),
    [(0.0, 0.5), (0.5, 1.0), (1.0, 1.5)],
    ids=["low", "mid", "high"],
)
def test_each_pause_is_drawn_around_the_doubling_step(
    monkeypatch: pytest.MonkeyPatch, pauses: list[float], share: float, factor: float
):
    _draw(monkeypatch, share)
    with _serving(_Node([503] * 4)) as node:
        assert RpcClient(node.url).block_number() > 0
    assert pauses == pytest.approx([step * factor for step in STEPS])


def test_two_reads_that_fail_together_pause_by_their_own_draws(
    monkeypatch: pytest.MonkeyPatch, pauses: list[float]
):
    _draw(monkeypatch, 0.0, 0.2, 0.4, 0.6, 1.0, 0.8, 0.6, 0.4)
    with _serving(_Node([429, 429, 429, 429, 200, 429, 429, 429, 429])) as node:
        RpcClient(node.url).block_number()
        RpcClient(node.url).block_number()
    assert pauses[:4] == pytest.approx([0.0625, 0.175, 0.45, 1.1])
    assert pauses[4:] == pytest.approx([0.1875, 0.325, 0.55, 0.9])


def test_an_undirected_draw_stays_around_its_step(pauses: list[float]):
    """With the real `random`: nothing here tells it what to draw."""
    with _serving(_Node([503] * 4)) as node:
        RpcClient(node.url).block_number()
    for step, pause in zip(STEPS, pauses, strict=True):
        assert step * 0.5 <= pause <= step * 1.5


def test_a_connection_that_fails_carries_no_retry_after(
    monkeypatch: pytest.MonkeyPatch, pauses: list[float]
):
    _draw(monkeypatch, 0.5)
    with _serving(_Node(["drop"] * 4, retry_after="3")) as node:
        assert RpcClient(node.url).block_number() > 0
    assert pauses == pytest.approx(STEPS)


@pytest.mark.parametrize("status", [429, 503])
def test_a_retry_after_is_waited_out_before_the_backoff(
    monkeypatch: pytest.MonkeyPatch, pauses: list[float], status: int
):
    _draw(monkeypatch, 0.5)
    with _serving(_Node([status] * 2, retry_after="2")) as node:
        assert RpcClient(node.url).block_number() > 0
    assert pauses == pytest.approx([2 + 0.125, 2 + 0.25])


@pytest.mark.parametrize("asked", ["86400", "9" * 400, "Fri, 31 Dec 9999 23:59:59 GMT"])
def test_a_retry_after_cannot_stall_a_read(
    monkeypatch: pytest.MonkeyPatch, pauses: list[float], asked: str
):
    _draw(monkeypatch, 1.0)
    with (
        _serving(_Node([429] * 9, retry_after=asked)) as node,
        pytest.raises(requests.HTTPError),
    ):
        RpcClient(node.url).block_number()
    assert pauses == pytest.approx([CAP + step * 1.5 for step in STEPS])
    assert sum(pauses) < 23


@pytest.mark.parametrize("asked", ["soon", "-5", "1.5", "0x10", "", "nan", "inf"])
def test_an_unreadable_retry_after_leaves_the_backoff(
    monkeypatch: pytest.MonkeyPatch, pauses: list[float], asked: str
):
    _draw(monkeypatch, 0.5)
    with _serving(_Node([429] * 4, retry_after=asked)) as node:
        assert RpcClient(node.url).block_number() > 0
    assert pauses == pytest.approx(STEPS)


@pytest.mark.parametrize(
    "method", ["eth_sendRawTransaction", "eth_getLogs"], ids=lambda method: method
)
def test_a_retry_after_does_not_make_an_unrepeated_method_repeat(
    pauses: list[float], method: str
):
    with (
        _serving(_Node([429] * 9, retry_after="1")) as node,
        pytest.raises(requests.HTTPError),
    ):
        READS[method](RpcClient(node.url))
    assert len(node.requests) == 1
    assert pauses == []


@given(
    attempt=st.integers(1, 4),
    asked_s=st.floats(0, CAP),
    share=st.floats(0, 1),
)
def test_a_pause_is_never_shorter_than_asked_nor_much_longer(
    attempt: int, asked_s: float, share: float
):
    """Whatever is drawn: the pause covers the wait the server asked for, and
    exceeds it by between half and one and a half of the attempt's step."""
    uniform = lambda low, high: low + (high - low) * share  # noqa: E731
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rpc, "random", SimpleNamespace(uniform=uniform))
        pause = rpc._retry_pause_s(attempt, asked_s)
    step = STEPS[attempt - 1]
    assert asked_s + step * 0.5 - 1e-9 <= pause <= asked_s + step * 1.5 + 1e-9


# ── The header ──────────────────────────────────────────────────────────


_NUMBER = st.integers(-(10**30), 10**30).map(str) | st.from_regex(r"[0-9]{1,40}")
_DATE_LIKE = st.builds(
    "{}, {} {} {} {}:{}:{} {}".format,
    st.sampled_from(["Mon", "Thu", "Xyz"]),
    _NUMBER,
    st.sampled_from(["Jan", "Dec", "Xyz"]),
    _NUMBER,
    _NUMBER,
    _NUMBER,
    _NUMBER,
    st.sampled_from(["GMT", "UT", "-0000", "EST", ""]) | _NUMBER.map("+{}".format),
)


@given(st.text() | _DATE_LIKE)
@example("Thu, 31 Dec 99999999999999999999 12:00:00 GMT")
@example("Thu, 31 Dec 2026 12:00:00 +99999999999999999999")
@example("Thu, 31 Dec 2026 99999999999999999999:00:00 GMT")
@example("Thu, 99999999999999999999 Dec 2026 12:00:00 GMT")
@example("")
@example("1e3")
@example("1_0")
@example("\u00b2")
@example("\u0663")
@example("Thu, 31 Dec 2026 12:00:03 -0000")
@example("Mon, 01 Jan 0001 00:00:00 +2359")
@example("Fri, 31 Dec 9999 23:59:59 -2359")
def test_no_retry_after_asks_for_more_than_the_cap(value: str):
    assert 0 <= rpc._parse_retry_after(value, NOW) <= CAP


@given(st.integers(0, 10**12), st.sampled_from(["", " ", "\t"]))
def test_a_count_of_seconds_is_taken_up_to_the_cap(seconds: int, padding: str):
    value = f"{padding}{seconds}{padding}"
    assert rpc._parse_retry_after(value, NOW) == min(seconds, CAP)


@given(st.integers(-(10**9), 10**9))
@example(0)
@example(3)
@example(-3)
def test_an_http_date_is_taken_as_the_time_left_until_it(seconds: int):
    at = format_datetime(NOW + timedelta(seconds=seconds), usegmt=True)
    assert rpc._parse_retry_after(at, NOW) == min(max(seconds, 0), CAP)


def test_a_date_without_a_zone_is_read_as_utc():
    assert rpc._parse_retry_after("Thu, 31 Dec 2026 12:00:03 -0000", NOW) == 3
