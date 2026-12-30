"""Etherscan V2 client: contract names (cached in a `ContractCache`) and
contract creation transactions. Every lookup needs an API key; without one,
names come from the cache only."""

from __future__ import annotations

import http.client
import json
import threading
import time
from urllib.parse import urlencode
from urllib.request import urlopen

from eth_typing import HexAddress

from ipor_fusion.cache import (
    ContractCache,
    cache_get,
    cache_key,
    cache_put,
    default_contract_cache,
)
from ipor_fusion.types import ChainId, TxHash, parse_tx_hash

ETHERSCAN_V2_URL = "https://api.etherscan.io/v2/api"

SUPPORTED_CHAINS: frozenset[ChainId] = frozenset(
    ChainId(cid) for cid in (1, 42161, 8453, 10, 137, 56, 43114, 250)
)

_MAX_RETRIES = 3
_RETRY_DELAY = 1.0


class _RateLimiter:
    def __init__(self, calls_per_second: float = 2.5):
        self._min_interval = 1.0 / calls_per_second
        self._lock = threading.Lock()
        self._last_call = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            if (elapsed := now - self._last_call) < self._min_interval:
                time.sleep(self._min_interval - elapsed)
            self._last_call = time.monotonic()


_etherscan_limiter = _RateLimiter(2.5)


def get_contract_name(
    chain_id: ChainId,
    address: HexAddress,
    *,
    api_key: str | None = None,
    cache: ContractCache | None = None,
) -> str:
    """The verified contract name at ``address``, ``""`` when unknown. Read from
    ``cache`` first (default: the file cache, `default_contract_cache`; pass a
    context's ``ctx.cache`` to share its policy), else from Etherscan when
    ``api_key`` is set; a name found there is cached, its absence is not."""
    store = default_contract_cache() if cache is None else cache
    key = cache_key(chain_id, address, "name")
    if cached := cache_get(store, [key]).get(key):
        return cached
    if name := _fetch_contract_name(chain_id, address, api_key):
        cache_put(store, {key: name})
        return name
    return ""


def get_deployment_tx(
    chain_id: ChainId, address: HexAddress, *, api_key: str | None = None
) -> tuple[TxHash | None, str | None]:
    """Return ``(tx_hash, error)`` for a contract deployment.

    ``error`` is a short machine-readable code when ``tx_hash`` is None and the
    failure has a known cause; ``None`` means either success or a benign empty
    result (e.g. Etherscan responded with "No data found").
    """
    return _fetch_contract_creation_tx(chain_id, address, api_key)


def _creation_tx_hash(raw: object) -> tuple[TxHash | None, str | None]:
    if not raw:
        return None, None
    if not isinstance(raw, str):
        return None, "malformed-tx-hash"
    try:
        return parse_tx_hash(raw), None
    except ValueError:
        return None, "malformed-tx-hash"


def _read_document(url: str) -> dict[str, object]:
    """The explorer's answer; raises ``ValueError`` on anything but a JSON object,
    as on any other unreadable document."""
    with urlopen(url, timeout=10) as resp:  # noqa: S310
        data = json.loads(resp.read().decode())
    if not isinstance(data, dict):
        raise ValueError("the explorer's answer is not a JSON object")
    return data


def _first_entry(data: dict[str, object]) -> dict[str, object]:
    """The first entry of a successful answer's ``result``; ``ValueError`` unless
    that is a list that starts with an object."""
    result = data.get("result")
    if not isinstance(result, list) or not result or not isinstance(result[0], dict):
        raise ValueError("the explorer's result is not a list of objects")
    return result[0]


def _fetch_contract_creation_tx(
    chain_id: ChainId, address: HexAddress, api_key: str | None = None
) -> tuple[TxHash | None, str | None]:
    if chain_id not in SUPPORTED_CHAINS:
        return None, "chain-not-supported"
    if not api_key:
        return None, "no-api-key"

    params: dict[str, str] = {
        "chainid": str(chain_id),
        "module": "contract",
        "action": "getcontractcreation",
        "contractaddresses": address,
        "apikey": api_key,
    }

    url = f"{ETHERSCAN_V2_URL}?{urlencode(params)}"
    last_error: str | None = "fetch-failed"
    for attempt in range(_MAX_RETRIES):
        _etherscan_limiter.wait()
        try:
            data = _read_document(url)
            if data.get("status") == "1" and data.get("result"):
                return _creation_tx_hash(_first_entry(data).get("txHash"))
            result_text = str(data.get("result", "")).lower()
            if "free api access is not supported" in result_text:
                return None, "etherscan-paid-tier-required"
            if "rate limit" in result_text:
                last_error = "rate-limited"
                time.sleep(_RETRY_DELAY * (attempt + 1))
                continue
            # status=0 with "No data found" — benign, no error
            last_error = None
        except (OSError, ValueError, RecursionError, http.client.HTTPException):
            last_error = "fetch-failed"
        break
    return None, last_error


def _fetch_getsourcecode(
    chain_id: ChainId, address: HexAddress, api_key: str | None = None
) -> dict[str, object] | None:
    if chain_id not in SUPPORTED_CHAINS:
        return None
    if not api_key:
        return None

    params: dict[str, str] = {
        "chainid": str(chain_id),
        "module": "contract",
        "action": "getsourcecode",
        "address": address,
        "apikey": api_key,
    }

    url = f"{ETHERSCAN_V2_URL}?{urlencode(params)}"
    for attempt in range(_MAX_RETRIES):
        _etherscan_limiter.wait()
        try:
            data = _read_document(url)
            if data.get("status") == "1" and data.get("result"):
                return _first_entry(data)
            if "rate limit" in str(data.get("result", "")).lower():
                time.sleep(_RETRY_DELAY * (attempt + 1))
                continue
        except (OSError, ValueError, RecursionError, http.client.HTTPException):
            pass
        break
    return None


def _fetch_contract_name(
    chain_id: ChainId, address: HexAddress, api_key: str | None = None
) -> str | None:
    result = _fetch_getsourcecode(chain_id, address, api_key)
    if result is None:
        return None
    name = result.get("ContractName")
    return name if isinstance(name, str) and name else None
