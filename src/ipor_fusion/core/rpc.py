"""The SDK's own JSON-RPC client: exactly the methods the SDK calls, over HTTP."""

from __future__ import annotations

import itertools
import json
import random
import time
from collections import deque
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import cast

import requests
from eth_typing import BlockNumber, ChecksumAddress
from eth_utils import encode_hex
from hexbytes import HexBytes

from ipor_fusion.about import package_version
from ipor_fusion.core import rpc_codec as codec
from ipor_fusion.core.rpc_types import (
    BlockId,
    CallParams,
    LogFilter,
    RpcBlock,
    RpcLog,
    RpcReceipt,
    RpcTransaction,
)
from ipor_fusion.errors import (
    MalformedRpcResponseError,
    RpcResponseError,
    TransactionNotFoundError,
)
from ipor_fusion.types import ChainId, Nonce, TxHash, Wei

DEFAULT_TIMEOUT_S = 30.0
DEFAULT_RECEIPT_TIMEOUT_S = 120.0
# The share of the time already waited that the receipt wait pauses for before
# it asks again.
_POLL_GROWTH = 0.1

# Methods repeated after a failure that may pass. Absent on purpose:
# eth_sendRawTransaction (a post whose answer was lost may be in the mempool;
# once mined, its repeat fails with "nonce too low"), eth_getLogs (the log scan
# narrows a rejected range itself) and eth_simulateV1 (one slow run is not worth
# five).
_RETRIED = frozenset(
    {
        "eth_blockNumber",
        "eth_call",
        "eth_chainId",
        "eth_estimateGas",
        "eth_gasPrice",
        "eth_getBlockByHash",
        "eth_getBlockByNumber",
        "eth_getCode",
        "eth_getStorageAt",
        "eth_getTransactionByHash",
        "eth_getTransactionCount",
        "eth_getTransactionReceipt",
    }
)
_EXECUTES = frozenset({"eth_call", "eth_estimateGas"})
_ATTEMPTS = 5
_BACKOFF_S = 0.125
# The longest wait one ``Retry-After`` is given. The header is the server's
# word: a wrong or hostile one must not stall a read.
_RETRY_AFTER_CAP_S = 5.0
_TRANSIENT_STATUS = frozenset({408, 425, 429})
_SERVER_ERROR = 500


class RpcClient:
    """A JSON-RPC endpoint over HTTP, safe to share across threads.

    A failed request raises requests' own exception when no usable HTTP answer
    came, and an `RpcError` when the node answered. ``slots`` is entered around
    every request, retries included: a semaphore there bounds the requests in
    flight.

    A read that fails in a way that may pass is repeated up to four times. The
    pause doubles from 0.125 s and is drawn between half and one and a half of
    that, so requests that failed together do not come back together; a
    ``Retry-After`` header adds the wait it asks for, at most 5 s each time.

    Every method goes through `request`: a subclass that overrides it changes
    the transport (other headers, a cache, a recorded chain) and keeps the
    decoding.
    """

    def __init__(
        self,
        url: str,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        slots: AbstractContextManager[object] | None = None,
    ):
        self._url = url
        self._timeout_s = timeout_s
        self._slots = slots if slots is not None else nullcontext()
        self._ids = itertools.count(1)
        self._idle: deque[requests.Session] = deque()
        self._headers = {
            "Content-Type": "application/json",
            "User-Agent": f"ipor-fusion.py/{package_version()}",
        }

    def request(self, method: str, params: Sequence[object]) -> object:
        """The ``result`` of ``method``, as the node sent it."""
        request_id = next(self._ids)
        body = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": method,
                "params": list(params),
            }
        ).encode()
        with self._slots:
            content = self._post(body, attempts=_ATTEMPTS if method in _RETRIED else 1)
        try:
            response: object = json.loads(content)
        except (ValueError, RecursionError) as exc:
            raise MalformedRpcResponseError(
                f"not JSON: {content[:200].decode(errors='replace')!r}"
            ) from exc
        return codec.unwrap(response, request_id, executes=method in _EXECUTES)

    def _post(self, body: bytes, *, attempts: int) -> bytes:
        attempt = 0
        while True:
            try:
                with self._session() as session:
                    response = session.post(
                        self._url,
                        data=body,
                        headers=self._headers,
                        timeout=self._timeout_s,
                    )
                response.raise_for_status()
                return response.content
            except requests.RequestException as exc:
                attempt += 1
                if attempt == attempts or not _may_pass(exc):
                    raise
                pause = _retry_pause_s(attempt, _retry_after_s(exc))
            time.sleep(pause)

    @contextmanager
    def _session(self) -> Iterator[requests.Session]:
        """A session no other thread holds, so that connections are reused
        without sharing one: requests does not promise a thread-safe session."""
        try:
            session = self._idle.pop()
        except IndexError:
            session = requests.Session()
        try:
            yield session
        finally:
            self._idle.append(session)

    # ── Chain ───────────────────────────────────────────────────────────

    def chain_id(self) -> ChainId:
        return ChainId(codec.decode_quantity(self.request("eth_chainId", [])))

    def block_number(self) -> BlockNumber:
        return BlockNumber(codec.decode_quantity(self.request("eth_blockNumber", [])))

    def gas_price(self) -> Wei:
        return Wei(codec.decode_quantity(self.request("eth_gasPrice", [])))

    def get_block(self, block: BlockId) -> RpcBlock:
        """The block with its transactions' hashes, or `BlockNotFoundError`."""
        encoded = codec.encode_block(block)
        by = "Hash" if codec.is_block_hash(encoded) else "Number"
        result = self.request(f"eth_getBlockBy{by}", [encoded, False])
        if result is None:
            raise codec.block_not_found(encoded)
        return cast(RpcBlock, codec.decode_block(result))

    def get_logs(self, log_filter: LogFilter) -> list[RpcLog]:
        """Logs of a filter object; ``fromBlock`` and ``toBlock`` take block
        numbers as ``int``."""
        params = [codec.encode_fields(log_filter)]
        logs = codec.decode_logs(self.request("eth_getLogs", params))
        return cast(list[RpcLog], logs)

    # ── Accounts and calls ──────────────────────────────────────────────

    def call(self, transaction: CallParams, block: BlockId) -> HexBytes:
        """Return data of ``eth_call``, or `ContractRevertError`. An
        ``OffchainLookup`` revert (EIP-3668) is a revert like any other: the
        URL in it is the contract's choice and is never followed."""
        params = [codec.encode_fields(transaction), codec.encode_block(block)]
        return codec.decode_bytes(self.request("eth_call", params))

    def estimate_gas(self, transaction: CallParams, block: BlockId) -> int:
        params = [codec.encode_fields(transaction), codec.encode_block(block)]
        return codec.decode_quantity(self.request("eth_estimateGas", params))

    def get_code(self, address: ChecksumAddress, block: BlockId) -> HexBytes:
        params = [address, codec.encode_block(block)]
        return codec.decode_bytes(self.request("eth_getCode", params))

    def get_storage_at(
        self, address: ChecksumAddress, slot: int, block: BlockId
    ) -> HexBytes:
        params = [address, codec.encode_quantity(slot), codec.encode_block(block)]
        return codec.decode_bytes(self.request("eth_getStorageAt", params))

    def get_transaction_count(self, address: ChecksumAddress, block: BlockId) -> Nonce:
        params = [address, codec.encode_block(block)]
        count = self.request("eth_getTransactionCount", params)
        return Nonce(codec.decode_quantity(count))

    # ── Transactions ────────────────────────────────────────────────────

    def send_raw_transaction(self, raw: bytes) -> HexBytes:
        """Post a signed transaction once; its hash as the node reports it."""
        return codec.decode_hash(
            self.request("eth_sendRawTransaction", [encode_hex(raw)])
        )

    def get_transaction(self, tx_hash: TxHash) -> RpcTransaction:
        """The transaction, or `TransactionNotFoundError`."""
        result = self.request("eth_getTransactionByHash", [tx_hash])
        if result is None:
            raise TransactionNotFoundError(f"the node has no transaction {tx_hash}")
        return cast(RpcTransaction, codec.decode_transaction(result))

    def get_transaction_receipt(self, tx_hash: TxHash) -> RpcReceipt | None:
        """The receipt, or ``None`` while the node has none: the transaction is
        unknown, pending, or the node is still indexing it."""
        try:
            result = self.request("eth_getTransactionReceipt", [tx_hash])
        except TransactionNotFoundError:
            return None
        except RpcResponseError as exc:
            # Geth: "transaction indexing is in progress"
            if "index" in exc.message and "progress" in exc.message:
                return None
            raise
        if result is None:
            return None
        return cast(RpcReceipt, codec.decode_receipt(result))

    def wait_for_receipt(
        self,
        tx_hash: TxHash,
        *,
        timeout_s: float = DEFAULT_RECEIPT_TIMEOUT_S,
        poll_s: float = 0.1,
        max_poll_s: float = 2.0,
    ) -> RpcReceipt | None:
        """The receipt once there is one, or ``None`` after ``timeout_s``.

        After an answer without a receipt the wait pauses before it asks
        again: for ``poll_s`` at first and longer as the wait goes on, a tenth
        of the time already waited, at most ``max_poll_s``. ``max_poll_s`` at
        or below ``poll_s`` keeps the pause at ``poll_s``.

        A pause never runs past the deadline: the last one ends there and one
        more request follows, so the wait is ``timeout_s`` and the time that
        request takes.
        """
        started = time.monotonic()
        deadline = started + timeout_s
        while True:
            receipt = self.get_transaction_receipt(tx_hash)
            now = time.monotonic()
            if receipt is not None or now >= deadline:
                return receipt
            pause = max(poll_s, min(max_poll_s, (now - started) * _POLL_GROWTH))
            time.sleep(min(pause, deadline - now))


def _may_pass(exc: requests.RequestException) -> bool:
    """Whether the same request may succeed a moment later: the connection
    failed or broke, or the status is a rate limit or a server's failure. A
    rejected key or parameter (400, 401, 403) stays rejected."""
    if isinstance(exc, requests.HTTPError):
        status = exc.response.status_code
        return status in _TRANSIENT_STATUS or status >= _SERVER_ERROR
    return isinstance(
        exc,
        (
            requests.ConnectionError,
            requests.Timeout,
            requests.exceptions.ChunkedEncodingError,
        ),
    )


def _retry_pause_s(attempt: int, asked_s: float) -> float:
    """The pause before repeat ``attempt``: the ``asked_s`` of the answer's
    ``Retry-After``, then the doubling backoff, drawn between half and one and a
    half of it so that requests that failed together do not come back
    together."""
    backoff = _BACKOFF_S * 2 ** (attempt - 1)
    spread = random.uniform(0.5, 1.5)  # noqa: S311 - spreads retries, guards nothing
    return asked_s + backoff * spread


def _retry_after_s(exc: requests.RequestException) -> float:
    """What the failed answer's ``Retry-After`` asks for, 0 without one."""
    if not isinstance(exc, requests.HTTPError):
        return 0.0
    value = exc.response.headers.get("Retry-After")
    return 0.0 if value is None else _parse_retry_after(value, datetime.now(UTC))


def _parse_retry_after(value: str, now: datetime) -> float:
    """The seconds a ``Retry-After`` value asks to wait from ``now``, between 0
    and `_RETRY_AFTER_CAP_S`: a count of seconds or an HTTP date (RFC 9110,
    10.2.3). Anything else asks for nothing."""
    value = value.strip()
    if value.isascii() and value.isdigit():
        return min(float(value), _RETRY_AFTER_CAP_S)
    try:
        at = parsedate_to_datetime(value)
    except (ValueError, OverflowError):  # OverflowError: a field of many digits
        return 0.0
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return min(max((at - now).total_seconds(), 0.0), _RETRY_AFTER_CAP_S)
