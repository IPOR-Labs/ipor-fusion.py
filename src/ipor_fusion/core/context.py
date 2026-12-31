from __future__ import annotations

import copy
import logging
import re
import threading
import time
from typing import TYPE_CHECKING

from eth_typing import ChecksumAddress, HexStr
from eth_utils import encode_hex, to_checksum_address
from hexbytes import HexBytes
from requests import ConnectionError as RequestsConnectionError
from requests import ConnectTimeout
from urllib3.exceptions import MaxRetryError, NewConnectionError

from ipor_fusion.cache import ContractCache, default_contract_cache
from ipor_fusion.chains import GET_LOGS_RANGE_HINTS
from ipor_fusion.core.block_witness import WitnessLog
from ipor_fusion.core.logs import (
    DEFAULT_LOG_SCAN_MAX_REQUESTS,
    DEFAULT_LOG_SCAN_TIMEOUT_S,
    LogSource,
    block_number,
    get_logs_adaptive,
)
from ipor_fusion.core.rpc import (
    DEFAULT_RECEIPT_TIMEOUT_S,
    DEFAULT_TIMEOUT_S,
    RpcClient,
)
from ipor_fusion.core.rpc_types import (
    BlockId,
    RpcBlock,
    RpcLog,
    RpcReceipt,
    TransactionParams,
)
from ipor_fusion.errors import (
    LogSourceUnavailable,
    RpcMethodUnavailableError,
    RpcResponseError,
    RpcTimeoutError,
    TransactionError,
    TransactionOutcomeUnknown,
    TransactionRejected,
    TransactionTimeout,
    get_revert_reason,
)
from ipor_fusion.types import ChainId, Nonce, TxHash, Wei, parse_tx_hash

if TYPE_CHECKING:
    from eth_account import Account

_SEND_CONNECT_ATTEMPTS = 3
_SEND_CONNECT_BACKOFF_S = 0.25
_OUTCOME_UNKNOWN = "Transaction outcome unknown; look up tx_hash before sending again"

# The node already holds a transaction of this hash. Geth, Nethermind and Reth
# answer "already known", Erigon prefixes it with "ALREADY_EXISTS: ", Besu
# answers "Known transaction". Only the whole message counts: the phrase inside
# another error ("fee too low to replace a known transaction") is not this
# answer. Its usual source is a gateway that repeats a post upstream.
_ALREADY_KNOWN = re.compile(
    r"\s*(?:already known|ALREADY_EXISTS: already known|Known transaction)\s*"
)


def _no_connection_made(exc: Exception) -> bool:
    """Whether a failed request provably sent nothing: no connection was made.

    requests raises ``ConnectTimeout`` for a connect timeout, but a
    ``ConnectionError`` around urllib3's ``NewConnectionError`` for a refused
    connection or a failed DNS lookup. A reset may come after the node read
    the body, so it does not count.
    """
    if isinstance(exc, ConnectTimeout):
        return True
    if not isinstance(exc, RequestsConnectionError) or not exc.args:
        return False
    cause = exc.args[0]
    return isinstance(cause, MaxRetryError) and isinstance(
        cause.reason, NewConnectionError
    )


_logger = logging.getLogger(__name__)


def _load_account() -> type[Account]:
    """eth-account's ``Account``, which only the ``signer`` extra installs."""
    try:
        from eth_account import Account
    except ImportError as exc:
        raise ImportError(
            "A private key requires extra dependencies. "
            "Install with: pip install 'ipor-fusion[signer]'"
        ) from exc
    return Account


class Web3Context:
    """A chain read through one `RpcClient`, with signing and dispatch of
    transactions.

    ``private_key`` needs the ``signer`` extra; without it the constructor raises
    ``ImportError``. Reads, and transactions built for an external ``signer``, do not.
    """

    DEFAULT_TRANSACTION_MAX_PRIORITY_FEE = 2_000_000_000
    GAS_PRICE_MARGIN = 25
    # maxFeePerGas ceiling as a multiple of the current base fee. EIP-1559
    # charges min(maxFeePerGas, baseFee + priority), so a high ceiling is free
    # insurance against the base fee rising between this read and the broadcast
    # (Arbitrum's base fee moves every block); too tight and the node rejects
    # the tx with "max fee per gas less than block base fee".
    BASE_FEE_HEADROOM_MULTIPLIER = 2
    # Against a degraded RPC every request blocks for all of it, and a
    # multi-call read (vault fetch, health check) fans that out into minutes of
    # wall clock. Long-running services should pass something tighter.
    DEFAULT_RPC_TIMEOUT_S = DEFAULT_TIMEOUT_S
    # RPC requests in flight at once through a `from_url` context. The vault
    # reads fan out on nested thread pools; this bounds what reaches the
    # provider, whatever the nesting, so a rate-limited endpoint sees a steady
    # stream instead of bursts.
    DEFAULT_MAX_CONCURRENT_REQUESTS = 8

    def __init__(
        self,
        rpc: RpcClient,
        chain_id: ChainId,
        *,
        signer: ChecksumAddress | None = None,
        private_key: str | None = None,
        gas_multiplier: float = 1.25,
        receipt_timeout_s: float = DEFAULT_RECEIPT_TIMEOUT_S,
        log_scan_timeout_s: float = DEFAULT_LOG_SCAN_TIMEOUT_S,
        log_scan_max_requests: int | None = DEFAULT_LOG_SCAN_MAX_REQUESTS,
        log_source: LogSource | None = None,
        cache: ContractCache | None = None,
    ):
        # Refused here: `send` reads it only after the transaction is posted.
        if not receipt_timeout_s >= 0:
            raise ValueError(
                f"receipt_timeout_s must be non-negative, got {receipt_timeout_s}"
            )
        self._rpc = rpc
        self._chain_id = chain_id
        # How long `send` waits for the receipt of a posted transaction.
        self._receipt_timeout_s = receipt_timeout_s
        # Bounds of every `get_logs` scan: wall clock, and eth_getLogs requests
        # (None: unbounded); see `core.logs.get_logs_adaptive`.
        self.log_scan_timeout_s = log_scan_timeout_s
        self.log_scan_max_requests = log_scan_max_requests
        # Asked first by `get_logs`; None scans the RPC only.
        self.log_source = log_source
        # None: the process-wide file cache (`cache.default_contract_cache`).
        self._cache = cache
        self._private_key = private_key
        self._gas_multiplier = gas_multiplier
        self._default_block: BlockId = "latest"
        self._block_witness: WitnessLog | None = None
        self._signer: ChecksumAddress | None = None

        # Loaded for any key, so a missing extra fails here and not in `send`.
        account_type = _load_account() if private_key else None
        if signer:
            self._signer = signer
        elif account_type is not None:
            self._signer = to_checksum_address(
                account_type.from_key(private_key).address
            )

    @property
    def rpc(self) -> RpcClient:
        return self._rpc

    @property
    def chain_id(self) -> ChainId:
        return self._chain_id

    @property
    def cache(self) -> ContractCache:
        """Where the SDK keeps immutable contract facts read through this
        context (token symbols and decimals, contract names, deployment
        blocks): the ``cache=`` passed in, else the file cache under
        ``$XDG_CACHE_HOME/ipor-fusion/``. Pass `NullCache()` to keep nothing."""
        return self._cache if self._cache is not None else default_contract_cache()

    @property
    def default_block(self) -> BlockId:
        """The block reads default to: ``"latest"`` unless this context came
        from `at_block`. Read-only; pin a copy with `at_block` instead."""
        return self._default_block

    def at_block(self, block: BlockId) -> Web3Context:
        """A copy of this context whose reads default to ``block``: same
        connection, signer, log source, cache and scan bounds. Pinning a copy leaves
        this context (and anything sharing it across threads) untouched."""
        pinned = copy.copy(self)
        pinned._default_block = block
        if pinned._block_witness and pinned._block_witness.block != block:
            pinned._block_witness = None
        return pinned

    @property
    def signer(self) -> ChecksumAddress | None:
        return self._signer

    @classmethod
    def from_url(
        cls,
        url: str,
        *,
        private_key: str | None = None,
        gas_multiplier: float = 1.25,
        receipt_timeout_s: float = DEFAULT_RECEIPT_TIMEOUT_S,
        request_timeout_s: float = DEFAULT_RPC_TIMEOUT_S,
        log_scan_timeout_s: float = DEFAULT_LOG_SCAN_TIMEOUT_S,
        log_scan_max_requests: int | None = DEFAULT_LOG_SCAN_MAX_REQUESTS,
        log_source: LogSource | None = None,
        cache: ContractCache | None = None,
        max_concurrent_requests: int
        | InFlightLimit
        | None = DEFAULT_MAX_CONCURRENT_REQUESTS,
    ) -> Web3Context:
        """A context on an HTTP provider at ``url``. ``max_concurrent_requests``
        bounds the RPC requests in flight: an ``int`` across every thread using
        this context, an `InFlightLimit` across every context it is passed to
        (share one per provider in a service that builds a context per
        request); ``None`` leaves them unbounded. ``receipt_timeout_s`` is how
        long `send` waits for a receipt before it raises `TransactionTimeout`."""
        if isinstance(max_concurrent_requests, int):
            max_concurrent_requests = InFlightLimit(max_concurrent_requests)
        rpc = RpcClient(url, timeout_s=request_timeout_s, slots=max_concurrent_requests)
        return cls(
            rpc=rpc,
            chain_id=rpc.chain_id(),
            private_key=private_key,
            gas_multiplier=gas_multiplier,
            receipt_timeout_s=receipt_timeout_s,
            log_scan_timeout_s=log_scan_timeout_s,
            log_scan_max_requests=log_scan_max_requests,
            log_source=log_source,
            cache=cache,
        )

    def call(
        self,
        to: ChecksumAddress,
        data: bytes,
        block: BlockId | None = None,
    ) -> HexBytes:
        return self._rpc.call({"to": to, "data": data}, self._resolve_block(block))

    def _resolve_block(self, block: BlockId | None) -> BlockId:
        return block if block is not None else self._default_block

    def build_transaction(
        self,
        to: ChecksumAddress,
        data: bytes,
        *,
        block: BlockId = "latest",
        nonce: int | None = None,
    ) -> TransactionParams:
        """Build the transaction dict for ``data`` against ``to`` without signing
        or broadcasting — the same dict `send` would submit, ready to hand to an
        external signer or to inspect for a gas/cost preview (`gas` and
        `maxFeePerGas` are both present).

        Needs a signer *address* (for the nonce read and gas estimation) but no
        private key; raises ``ValueError`` if no signer is configured. Because
        gas estimation executes the call, a would-revert transaction surfaces
        as the underlying revert rather than returning a dict. To observe
        *state changes* instead of cost, use `VaultSimulator`
        (`core/simulation.py`, `eth_simulateV1`) — it answers "what happens",
        this answers "what it costs / here's the transaction to sign" on any RPC.

        ``block`` pins the nonce, base fee and gas estimate to one block, so a
        preview is reproducible and matches a simulation pinned to the same
        parent. It is ``"latest"`` by default, not `default_block`: a dict
        built for signing must reflect the chain head. The ``eth_gasPrice``
        read that caps the priority fee has no block parameter and stays
        current.

        ``nonce`` overrides the signer's transaction count read at ``block``.
        A resend with the nonce of a transaction whose outcome is unknown is
        safe: at most one transaction with that nonce lands. While the first
        one is still pending, a node typically accepts the resend only at
        higher fees, which this method does not add. The signer's nonce
        shows that one of the two landed; both hashes show which.
        """
        signer = self._require_signer("build a transaction")
        if nonce is None:
            nonce = self._rpc.get_transaction_count(signer, block)
        elif nonce < 0:
            raise ValueError(f"nonce must be non-negative, got {nonce}")
        gas_price = self._rpc.gas_price()
        max_priority_fee_per_gas = self._get_max_priority_fee(gas_price)
        base_fee = self.get_block(block).get("baseFeePerGas")
        max_fee_per_gas = self._calculate_max_fee_per_gas(
            gas_price, base_fee, max_priority_fee_per_gas
        )
        data_hex = encode_hex(data)
        estimated_gas = self._estimate_gas(to, data_hex, signer, block)
        return {
            "chainId": self.chain_id,
            "gas": estimated_gas,
            "maxFeePerGas": max_fee_per_gas,
            "maxPriorityFeePerGas": max_priority_fee_per_gas,
            "to": to,
            "from": signer,
            "nonce": Nonce(nonce),
            "data": data_hex,
        }

    def _handle_receipt(self, tx_hash: TxHash, receipt: RpcReceipt) -> RpcReceipt:
        if receipt["status"] != 1:
            raise TransactionError(
                "Transaction failed",
                tx_hash=tx_hash,
                revert_reason=get_revert_reason(self._rpc, tx_hash, receipt),
            )
        return receipt

    def send(
        self, to: ChecksumAddress, data: bytes, *, nonce: int | None = None
    ) -> RpcReceipt:
        """Sign the `build_transaction` dict, post it, and wait for the
        receipt; a reverted transaction raises `TransactionError`.

        The post is sent once. A node's error answer to it raises
        `TransactionRejected` with the transaction's ``tx_hash`` and ``nonce``;
        the answer does not prove a refusal, so look up ``tx_hash`` before
        sending again. An "already known" answer (the whole message, as Geth,
        Erigon, Nethermind, Reth or Besu word it) means the node holds this
        very transaction, so ``send`` waits for its receipt as after an
        accepted post. A node that does not serve the method raises
        `RpcMethodUnavailableError`.

        A receipt wait that times out (after the context's
        ``receipt_timeout_s``, 120 s by default) raises `TransactionTimeout`,
        and any other failure of the post or the receipt wait
        `TransactionOutcomeUnknown`: the transaction may still land, so look up
        the exception's ``tx_hash`` or the signer's nonce before sending again,
        and resend with its ``nonce``. The ``nonce`` argument is passed to
        `build_transaction`.

        Only a post that never reached a node (a connect timeout, a refused
        connection) is repeated, a few times, before its transport error is
        raised.
        """
        if not self._private_key or not self._signer:
            raise ValueError("Private key required for sending transactions")
        transaction = self.build_transaction(to, data, nonce=nonce)
        signed_tx = _load_account().sign_transaction(transaction, self._private_key)
        tx_hash = parse_tx_hash(signed_tx.hash)
        sent_nonce = transaction["nonce"]
        self._post_raw_transaction(signed_tx.raw_transaction, tx_hash, sent_nonce)
        try:
            receipt = self._rpc.wait_for_receipt(
                tx_hash, timeout_s=self._receipt_timeout_s
            )
        except Exception as exc:
            raise TransactionOutcomeUnknown(
                _OUTCOME_UNKNOWN, tx_hash, sent_nonce
            ) from exc
        if receipt is None:
            raise TransactionTimeout(_OUTCOME_UNKNOWN, tx_hash, sent_nonce)
        return self._handle_receipt(tx_hash, receipt)

    def _post_raw_transaction(self, raw: bytes, tx_hash: TxHash, nonce: Nonce) -> None:
        for attempt in range(_SEND_CONNECT_ATTEMPTS):
            try:
                self._rpc.send_raw_transaction(raw)
                return
            except RpcMethodUnavailableError:
                raise
            except RpcTimeoutError as exc:
                raise TransactionOutcomeUnknown(
                    _OUTCOME_UNKNOWN, tx_hash, nonce
                ) from exc
            except RpcResponseError as exc:
                if _ALREADY_KNOWN.fullmatch(exc.message):
                    return
                raise TransactionRejected(
                    exc.message, exc.code, exc.data, tx_hash, nonce
                ) from exc
            except Exception as exc:
                if not _no_connection_made(exc):
                    raise TransactionOutcomeUnknown(
                        _OUTCOME_UNKNOWN, tx_hash, nonce
                    ) from exc
                if attempt == _SEND_CONNECT_ATTEMPTS - 1:
                    raise
                time.sleep(_SEND_CONNECT_BACKOFF_S * 2**attempt)

    def estimate_gas(
        self,
        to: ChecksumAddress,
        data: bytes,
        *,
        block: BlockId = "latest",
    ) -> int:
        """Estimate gas for ``data`` against ``to`` (gas-multiplier applied, as
        in `send`) without signing or broadcasting.

        Like `build_transaction`, needs a signer address but no private key, and
        raises ``ValueError`` if no signer is configured. A would-revert
        transaction raises the underlying revert rather than returning a number
        — the cheapest dry-run there is. ``block`` pins the estimate as in
        `build_transaction`.
        """
        signer = self._require_signer("estimate gas")
        return self._estimate_gas(to, encode_hex(data), signer, block)

    def get_logs(
        self,
        contract_address: ChecksumAddress,
        # Per position: one topic, or a list of alternatives (OR).
        topics: list[str | list[str]],
        from_block: BlockId | None = None,
        to_block: BlockId | None = None,
    ) -> list[RpcLog]:
        """Every matching log in the range, paged within the provider's
        `eth_getLogs` caps (`core.logs.get_logs_adaptive`); raises
        `LogScanError` rather than return a partial result. ``from_block=None``
        scans from the contract's creation; ``to_block=None`` ends at the
        context's default block, so a pinned context never sees later logs.

        With a `log_source` set, a filter on the event signature alone is
        asked there first; when it raises `LogSourceUnavailable` the RPC
        scan runs as without one."""
        end = block_number(self._rpc, self._resolve_block(to_block))
        if self.log_source is not None and len(topics) == 1:
            topic0 = [topics[0]] if isinstance(topics[0], str) else list(topics[0])
            start = 0 if from_block is None else block_number(self._rpc, from_block)
            try:
                return self.log_source.get_logs(
                    self.chain_id, contract_address, topic0, start, end
                )
            except LogSourceUnavailable as exc:
                _logger.warning(
                    "log source unavailable for %s on chain %s, scanning the RPC: %s",
                    contract_address,
                    self.chain_id,
                    exc,
                )
        return get_logs_adaptive(
            self._rpc,
            contract_address,
            topics,
            from_block,
            end,
            chain_id=self.chain_id,
            chunk_hint=GET_LOGS_RANGE_HINTS.get(self.chain_id),
            timeout_s=self.log_scan_timeout_s,
            max_requests=self.log_scan_max_requests,
        )

    def get_block(self, block: BlockId | None = None) -> RpcBlock:
        """The block at ``block``, the context's default block when ``None``."""
        return self._rpc.get_block(self._resolve_block(block))

    def get_storage_at(
        self,
        address: ChecksumAddress,
        slot: int,
        block: BlockId | None = None,
    ) -> HexBytes:
        return self._rpc.get_storage_at(address, slot, self._resolve_block(block))

    def _estimate_gas(
        self,
        to: ChecksumAddress,
        data: HexStr,
        from_address: ChecksumAddress,
        block: BlockId = "latest",
    ) -> int:
        estimated = self._rpc.estimate_gas(
            {"to": to, "from": from_address, "data": data}, block
        )
        # State can shift between estimate and execution, so pad the limit; it is
        # only a ceiling, and unused gas is not charged.
        return int(self._gas_multiplier * estimated)

    def _calculate_max_fee_per_gas(
        self, gas_price: Wei, base_fee: Wei | None, max_priority_fee_per_gas: Wei
    ) -> Wei:
        # Prefer a base-fee-relative ceiling on EIP-1559 chains; fall back to a
        # gas-price margin where the block carries no base fee.
        if base_fee is None:
            return Wei(gas_price + self._percent_of(gas_price, self.GAS_PRICE_MARGIN))
        return Wei(
            base_fee * self.BASE_FEE_HEADROOM_MULTIPLIER + max_priority_fee_per_gas
        )

    def _get_max_priority_fee(self, gas_price: Wei) -> Wei:
        return Wei(min(self.DEFAULT_TRANSACTION_MAX_PRIORITY_FEE, gas_price // 10))

    def _require_signer(self, action: str) -> ChecksumAddress:
        if self.signer is None:
            raise ValueError(f"Signer required to {action}")
        return self.signer

    @staticmethod
    def _percent_of(value: int, percentage: int) -> int:
        return value * percentage // 100


class InFlightLimit:
    """A bound on the RPC requests in flight, shareable across contexts.

    Every `RpcClient` it is the ``slots`` of (as
    ``Web3Context.from_url(max_concurrent_requests=limit)`` makes it) takes a
    slot from the same semaphore for each request, so several contexts on one
    provider, or a service that builds a context per request, stay within
    ``limit`` in total. A failed request releases its slot.
    """

    def __init__(self, limit: int):
        if limit < 1:
            raise ValueError(f"an in-flight limit must be at least 1, got {limit}")
        self._limit = limit
        self._slots = threading.BoundedSemaphore(limit)

    @property
    def limit(self) -> int:
        return self._limit

    def __enter__(self) -> None:
        self._slots.acquire()

    def __exit__(self, *_exc: object) -> None:
        self._slots.release()


def witness_batches(pinned: Web3Context, log: WitnessLog | None) -> None:
    """Make the Multicall3 batches of ``pinned``, a fresh `Web3Context.at_block`
    copy, report to ``log`` which block they ran in, and to the log the context
    already had. A stand-in context that implements only the reads is left
    alone."""
    if isinstance(pinned, Web3Context) and log is not None:
        log.parent = pinned._block_witness
        pinned._block_witness = log
