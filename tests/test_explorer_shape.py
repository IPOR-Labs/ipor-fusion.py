"""The explorer answers with JSON of any shape: a lookup trusts none of it.

Property: for every JSON value answered, neither lookup raises; the creation
lookup gives a transaction hash only for ``{"status": "1", "result": [{"txHash":
<hash>}, ...]}``, the name lookup a non-empty string only for the same with a
``ContractName`` string; a document that is not an object, or claims success with
a result that is not a list of objects, reads as any other unreadable document.
"""

from __future__ import annotations

import http.client
import json
from io import BytesIO
from unittest.mock import patch

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from ipor_fusion import explorer
from ipor_fusion.cache import NullCache

ADDRESS = "0x" + "ab" * 20
HASH = "0x" + "12" * 32

_SCALARS = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(-(2**70), 2**70),
    st.floats(allow_nan=False, allow_infinity=False),
    st.sampled_from(["", "0", "1", "Vault", HASH, "Max rate limit", "OK"]),
    st.text(max_size=8),
)
_KEYS = st.sampled_from(["status", "result", "txHash", "ContractName", "x"])
_JSON = st.recursive(
    _SCALARS,
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(_KEYS, children, max_size=3)
    ),
    max_leaves=8,
)
# Documents near the good one, so that the deeper shapes are reached.
_ENTRY = st.dictionaries(st.sampled_from(["txHash", "ContractName"]), _JSON, max_size=2)
_RESULT = st.one_of(_JSON, st.lists(st.one_of(_JSON, _ENTRY), max_size=2))
_DOCUMENT = st.one_of(
    _JSON,
    st.fixed_dictionaries(
        {"status": st.sampled_from(["1", "0", 1, None]), "result": _RESULT}
    ),
)


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(explorer.time, "sleep", lambda _seconds: None)


def _answer(document: object):
    body = json.dumps(document).encode()
    return patch.object(explorer, "urlopen", lambda *_a, **_k: BytesIO(body))


def _first_entry(document: object) -> dict | None:
    if not isinstance(document, dict) or document.get("status") != "1":
        return None
    result = document.get("result")
    if not isinstance(result, list) or not result or not isinstance(result[0], dict):
        return None
    return result[0]


def _wrong_shape(document: object) -> bool:
    if not isinstance(document, dict):
        return True
    claims = document.get("status") == "1" and bool(document.get("result"))
    return claims and _first_entry(document) is None


@settings(derandomize=True, max_examples=400, deadline=None)
@given(document=_DOCUMENT)
@example([1])
@example({"status": "1", "result": [1]})
@example({"status": "1", "result": "abc"})
@example({"status": "1", "result": 7})
@example({"status": "1", "result": [{"ContractName": 5}]})
def test_no_shape_of_answer_raises_or_passes_for_data(document):
    with _answer(document):
        tx_hash, error = explorer.get_deployment_tx(1, ADDRESS, api_key="k")
        name = explorer.get_contract_name(1, ADDRESS, api_key="k", cache=NullCache())

    entry = _first_entry(document)
    if entry and entry.get("txHash") == HASH:
        assert (tx_hash, error) == (HASH, None)
    if tx_hash is not None:
        assert entry is not None and str(entry["txHash"]).lower() == tx_hash
    expected = entry.get("ContractName") if entry else None
    assert name == (expected if isinstance(expected, str) else "")
    if _wrong_shape(document):
        assert (tx_hash, error) == (None, "fetch-failed")


class _Truncated(BytesIO):
    def read(self, *_args):
        raise http.client.IncompleteRead(b"{")


def _truncated(*_args, **_kwargs):
    return _Truncated()


def _bad_status(*_args, **_kwargs):
    raise http.client.BadStatusLine("garbage")


@pytest.mark.parametrize("urlopen", [_truncated, _bad_status])
def test_a_broken_http_answer_is_a_failed_fetch(urlopen, monkeypatch):
    monkeypatch.setattr(explorer, "urlopen", urlopen)

    assert explorer.get_deployment_tx(1, ADDRESS, api_key="k") == (
        None,
        "fetch-failed",
    )
    assert explorer.get_contract_name(1, ADDRESS, api_key="k", cache=NullCache()) == ""
