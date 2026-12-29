"""Downloaded and cached JSON nested past what the parser can follow: each reader
degrades as it does for any other unreadable document."""

from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import patch

import pytest
import requests

import ipor_fusion.registry as registry_module
from ipor_fusion import (
    FUSE_WHITELIST_READ_ERRORS,
    AddressRegistryError,
    MorphoApiError,
    explorer,
    fetch_address_registry,
    morpho_api,
)
from ipor_fusion.cache import FileContractCache
from ipor_fusion.crosschain.ccip import indexer
from ipor_fusion.types import ChainId

NESTED = [b"[" * 200_000, b'{"a":' * 200_000, b"[" * 200_000 + b"]" * 200_000]
UNPARSEABLE = [*NESTED, b"\xff"]
IDS = ["open-array", "open-object", "closed-array", "not-utf8"]

BASE = ChainId(8453)
ADDRESS = "0x1455717668fa96534f675856347a973fa907e922"


@pytest.fixture(autouse=True)
def _fresh_registry_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry_module, "_cache", {})


def _serve(monkeypatch: pytest.MonkeyPatch, raw: bytes) -> None:
    monkeypatch.setattr(registry_module, "_download", lambda url, timeout: raw)


@pytest.mark.parametrize("raw", UNPARSEABLE, ids=IDS)
def test_registry_reports_a_registry_error(
    monkeypatch: pytest.MonkeyPatch, raw: bytes
) -> None:
    _serve(monkeypatch, raw)

    with pytest.raises(AddressRegistryError):
        fetch_address_registry(BASE, stale_if_error=True)

    assert issubclass(AddressRegistryError, FUSE_WHITELIST_READ_ERRORS)


@pytest.mark.parametrize("raw", UNPARSEABLE, ids=IDS)
def test_registry_keeps_the_stale_copy(
    monkeypatch: pytest.MonkeyPatch, raw: bytes
) -> None:
    _serve(monkeypatch, json.dumps({"Fuse": ADDRESS}).encode())
    cached = fetch_address_registry(BASE)
    monkeypatch.setattr(registry_module, "_MOVING_REF_TTL", 0.0)
    _serve(monkeypatch, raw)

    assert fetch_address_registry(BASE, stale_if_error=True) is cached


@pytest.mark.parametrize("raw", UNPARSEABLE, ids=IDS)
def test_contract_cache_is_a_miss(tmp_path: Path, raw: bytes) -> None:
    path = tmp_path / "cache.json"
    path.write_bytes(raw)

    assert FileContractCache(path).get([(BASE, ADDRESS, "name")]) == {}


@pytest.mark.parametrize("raw", UNPARSEABLE, ids=IDS)
def test_explorer_reads_nothing(raw: bytes) -> None:
    with patch.object(explorer, "urlopen", side_effect=lambda *a, **k: io.BytesIO(raw)):
        assert explorer._fetch_getsourcecode(BASE, ADDRESS, "key") is None
        assert explorer._fetch_contract_creation_tx(BASE, ADDRESS, "key") == (
            None,
            "fetch-failed",
        )


@pytest.mark.parametrize("raw", UNPARSEABLE, ids=IDS)
def test_morpho_api_reports_its_error(raw: bytes) -> None:
    with (
        patch.object(morpho_api, "urlopen", return_value=io.BytesIO(raw)),
        pytest.raises(MorphoApiError, match="invalid JSON"),
    ):
        morpho_api._post_query("query", {}, 1.0)


@pytest.mark.parametrize("raw", UNPARSEABLE, ids=IDS)
def test_morpho_api_error_body_falls_back_to_the_reason(raw: bytes) -> None:
    error = morpho_api.HTTPError("url", 400, "Bad Request", {}, io.BytesIO(raw))

    assert morpho_api._error_detail(error) == "Bad Request"


@pytest.mark.parametrize("raw", UNPARSEABLE, ids=IDS)
def test_indexer_skips_the_answer(raw: bytes) -> None:
    response = requests.Response()
    response.status_code = 200
    response.encoding = "utf-8"
    response._content = raw

    with (
        patch.object(indexer.requests, "get", return_value=response),
        pytest.raises(indexer.VerifierResultUnavailable, match="malformed answer"),
    ):
        indexer.fetch_verifier_result(bytes(32), indexers=("https://indexer",))
