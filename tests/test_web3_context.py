# pyright: reportAttributeAccessIssue=false
"""Unit tests for Web3Context — a mocked `RpcClient`, no network required."""

import json
import socket
import threading
import time
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import ANY, MagicMock, create_autospec, patch

import pytest
import requests
from _wire import URL, answering, error, result
from eth_abi import encode
from eth_account import Account
from eth_account.typed_transactions import TypedTransaction
from eth_utils import is_checksum_address, keccak, to_checksum_address, to_hex
from hexbytes import HexBytes
from requests.exceptions import (
    ChunkedEncodingError,
    ConnectTimeout,
    HTTPError,
    ReadTimeout,
)
from requests.exceptions import ConnectionError as RequestsConnectionError
from urllib3.exceptions import (
    MaxRetryError,
    NameResolutionError,
    NewConnectionError,
    ProtocolError,
    SSLError,
)

from ipor_fusion import InFlightLimit
from ipor_fusion.core.context import (
    Web3Context,
    _no_connection_made,
)
from ipor_fusion.core.contract import Call
from ipor_fusion.core.oracle import PriceOracleMiddleware, price_oracle_middleware
from ipor_fusion.core.rpc import RpcClient
from ipor_fusion.errors import (
    ContractRevertError,
    LogSourceUnavailable,
    MalformedRpcResponseError,
    RpcMethodUnavailableError,
    RpcResponseError,
    RpcTimeoutError,
    TransactionError,
    TransactionNotFoundError,
    TransactionOutcomeUnknown,
    TransactionRejected,
    TransactionTimeout,
)
from ipor_fusion.types import ChainId, Nonce, parse_tx_hash

ADDR = to_checksum_address("0x1111111111111111111111111111111111111111")
TO_ADDR = to_checksum_address("0x2222222222222222222222222222222222222222")

# A valid Ethereum private key (32 bytes, hex-encoded)
PRIVATE_KEY = "0x" + "ab" * 32


def _make_ctx(
    signer=None,
    private_key=None,
    gas_multiplier=1.25,
    **options,
):
    """Build a Web3Context with a mocked RpcClient instance."""
    rpc = create_autospec(RpcClient, instance=True)
    return Web3Context(
        rpc=rpc,
        chain_id=ChainId(1),
        signer=signer,
        private_key=private_key,
        gas_multiplier=gas_multiplier,
        **options,
    )


# ── Constructor branches ────────────────────────────────────────────────


class TestConstructor:
    def test_signer_from_explicit_address(self):
        ctx = _make_ctx(signer=ADDR)
        assert ctx.signer == ADDR

    def test_signer_from_private_key(self):
        ctx = _make_ctx(private_key=PRIVATE_KEY)
        assert ctx.signer is not None
        # The derived address should be a valid checksum address
        assert is_checksum_address(ctx.signer)

    def test_no_signer_when_neither_provided(self):
        ctx = _make_ctx()
        assert ctx.signer is None

    def test_properties(self):
        ctx = _make_ctx(signer=ADDR)
        assert ctx.chain_id == ChainId(1)
        assert ctx.rpc is not None

    @pytest.mark.parametrize("timeout_s", [-1.0, float("-inf"), float("nan")])
    def test_a_receipt_timeout_no_wait_can_take_is_refused(self, timeout_s):
        """Before anything is posted: `send` reads it only after the post."""
        with pytest.raises(ValueError, match="receipt_timeout_s"):
            _make_ctx(private_key=PRIVATE_KEY, receipt_timeout_s=timeout_s)


# ── from_url ────────────────────────────────────────────────────────────


class TestFromUrl:
    @patch("ipor_fusion.core.context.RpcClient", autospec=True)
    def test_from_url_creates_context(self, client):
        client.return_value.chain_id.return_value = 42161

        ctx = Web3Context.from_url(URL, private_key=PRIVATE_KEY, gas_multiplier=1.5)

        client.assert_called_once_with(
            URL, timeout_s=Web3Context.DEFAULT_RPC_TIMEOUT_S, slots=ANY
        )
        assert ctx.rpc is client.return_value
        assert ctx.chain_id == ChainId(42161)
        assert ctx.signer is not None

    @patch("ipor_fusion.core.context.RpcClient", autospec=True)
    def test_from_url_without_private_key(self, client):
        client.return_value.chain_id.return_value = 1
        assert Web3Context.from_url(URL).signer is None

    @patch("ipor_fusion.core.context.RpcClient", autospec=True)
    def test_from_url_passes_custom_request_timeout(self, client):
        client.return_value.chain_id.return_value = 1
        Web3Context.from_url(URL, request_timeout_s=10.0)
        client.assert_called_once_with(URL, timeout_s=10.0, slots=ANY)

    @patch("ipor_fusion.core.context.RpcClient", autospec=True)
    def test_from_url_passes_the_receipt_timeout(self, client):
        client.return_value.chain_id.return_value = 1
        client.return_value.get_transaction_count.return_value = 0
        client.return_value.gas_price.return_value = 10_000_000_000
        client.return_value.get_block.return_value = {"baseFeePerGas": 8_000_000_000}
        client.return_value.estimate_gas.return_value = 21000
        client.return_value.wait_for_receipt.return_value = {"status": 1}
        ctx = Web3Context.from_url(URL, private_key=PRIVATE_KEY, receipt_timeout_s=600)
        ctx.send(TO_ADDR, b"\x01")
        client.return_value.wait_for_receipt.assert_called_once_with(
            _posted_hash(ctx), timeout_s=600
        )

    def test_reads_do_not_refetch_the_chain_id(self):
        with answering(result("0x1" + "00" * 32)) as seen:
            ctx = Web3Context.from_url(URL)
            ctx.call(TO_ADDR, b"\x12\x34\x56\x78")
            ctx.call(TO_ADDR, b"\x12\x34\x56\x78")

        assert [r["method"] for r in seen] == ["eth_chainId", "eth_call", "eth_call"]


# ── RPC error shapes ────────────────────────────────────────────────────


REVM_REVERT = {
    "code": -32603,
    "message": "Failed to call: InvalidTransaction(Revert(RevertError { output: None }))",
}

HEADER_NOT_FOUND = {"code": -32603, "message": "header not found"}


def _wired_ctx() -> Web3Context:
    return Web3Context(RpcClient(URL), ChainId(999), private_key=PRIVATE_KEY)


# Refusals web3 took for a revert because of their `data` alone.
REFUSALS = [
    {"code": -32005, "message": "rate limited", "data": None},
    {"code": -32005, "message": "rate limited", "data": {"retry_after": 1}},
    {"code": -32005, "message": "rate limited", "data": {"data": "0x"}},
    {"code": -32000, "message": "upstream failed", "data": "all upstreams failed"},
]
REVERTS = [
    {"code": 3, "message": "execution reverted", "data": "0x"},
    {"code": 3, "message": "execution reverted", "data": None},
    {"code": 3, "message": "out of luck"},
    {"code": -32000, "message": "execution reverted"},
    {"code": -32015, "message": "VM execution error.", "data": "Reverted 0x"},
    {"code": -32000, "message": "call failed", "data": "0x82b42900"},
    {"code": -32603, "message": "call failed", "data": {"data": "0x82b42900"}},
    {"code": -32603, "message": "Error: VM reverted", "data": {"txHash": "0x"}},
]


@pytest.mark.parametrize("read", ["call", "estimate_gas"])
class TestErrorShapes:
    @pytest.mark.parametrize("refusal", REFUSALS)
    def test_a_refused_read_is_an_rpc_error(self, read, refusal):
        with answering(error(refusal)), pytest.raises(RpcResponseError):
            getattr(_wired_ctx(), read)(TO_ADDR, b"\x31\x1d\x5c\x62")

    @pytest.mark.parametrize("revert", REVERTS)
    def test_a_revert_stays_a_revert(self, read, revert):
        with answering(error(revert)), pytest.raises(ContractRevertError):
            getattr(_wired_ctx(), read)(TO_ADDR, b"\x31\x1d\x5c\x62")

    def test_revm_style_revert_is_a_revert(self, read):
        with answering(error(REVM_REVERT)), pytest.raises(ContractRevertError):
            getattr(_wired_ctx(), read)(TO_ADDR, b"\x31\x1d\x5c\x62")

    def test_other_internal_errors_are_not_treated_as_reverts(self, read):
        with answering(error(HEADER_NOT_FOUND)), pytest.raises(RpcResponseError):
            getattr(_wired_ctx(), read)(TO_ADDR, b"\x31\x1d\x5c\x62")


def test_a_refused_oracle_probe_does_not_pick_a_middleware():
    """The probe tells two middleware versions apart by a revert."""
    with (
        answering(error(REFUSALS[0])),
        pytest.raises(RpcResponseError, match="rate limited"),
    ):
        price_oracle_middleware(_wired_ctx(), TO_ADDR)


def test_oracle_probe_treats_revm_style_revert_as_current_middleware():
    with answering(error(REVM_REVERT)):
        oracle = price_oracle_middleware(_wired_ctx(), TO_ADDR)

    assert type(oracle) is PriceOracleMiddleware


# ── send ────────────────────────────────────────────────────────────────


def _sending_ctx(**options) -> Web3Context:
    """Signs for real, on a mocked node that takes the post and mines it."""
    ctx = _make_ctx(private_key=PRIVATE_KEY, **options)
    rpc = ctx.rpc
    rpc.get_transaction_count.return_value = 0
    rpc.gas_price.return_value = 10_000_000_000
    rpc.get_block.return_value = {"baseFeePerGas": 8_000_000_000}
    rpc.estimate_gas.return_value = 21000
    rpc.wait_for_receipt.return_value = {"status": 1}
    return ctx


def _posted_hash(ctx: Web3Context) -> str:
    """The hash of the bytes last handed to the node."""
    return to_hex(keccak(ctx.rpc.send_raw_transaction.call_args.args[0]))


class TestSend:
    def test_send_raises_without_private_key(self):
        ctx = _make_ctx()
        with pytest.raises(ValueError, match="Private key required"):
            ctx.send(TO_ADDR, b"\x01\x02")

    def test_send_raises_with_signer_but_no_key(self):
        """Signer set explicitly but no private key — send should still fail."""
        ctx = _make_ctx(signer=ADDR)
        with pytest.raises(ValueError, match="Private key required"):
            ctx.send(TO_ADDR, b"\x01\x02")

    def test_send_success(self):
        ctx = _sending_ctx()
        receipt = ctx.send(TO_ADDR, b"\x01\x02")
        assert receipt["status"] == 1
        (raw,) = ctx.rpc.send_raw_transaction.call_args.args
        assert Account.recover_transaction(raw) == ctx.signer

    def test_send_signs_the_given_nonce(self):
        ctx = _sending_ctx()
        ctx.send(TO_ADDR, b"\x01\x02", nonce=41)
        (raw,) = ctx.rpc.send_raw_transaction.call_args.args
        assert TypedTransaction.from_bytes(HexBytes(raw)).as_dict()["nonce"] == 41
        ctx.rpc.get_transaction_count.assert_not_called()

    def test_a_revert_at_gas_estimation_sends_nothing(self):
        ctx = _sending_ctx()
        error = ContractRevertError("execution reverted")
        ctx.rpc.estimate_gas.side_effect = error
        with pytest.raises(ContractRevertError) as exc_info:
            ctx.send(TO_ADDR, b"\x01\x02")
        assert exc_info.value is error
        ctx.rpc.send_raw_transaction.assert_not_called()


# ── maxFeePerGas construction ────────────────────────────────────────────


GWEI = 1_000_000_000


def _build_tx(ctx, *, gas_price, block):
    """Drive build_transaction with stubbed nonce/gas_price/block/gas."""
    rpc = ctx.rpc
    rpc.get_transaction_count.return_value = 0
    rpc.gas_price.return_value = gas_price
    rpc.get_block.return_value = block
    rpc.estimate_gas.return_value = 21000
    return ctx.build_transaction(TO_ADDR, b"\x01\x02")


class TestMaxFeePerGas:
    def test_eip1559_ceiling_uses_base_fee_headroom(self):
        ctx = _make_ctx(signer=ADDR)
        tx = _build_tx(ctx, gas_price=20 * GWEI, block={"baseFeePerGas": 15 * GWEI})

        # priority = min(2 gwei default, gas_price // 10 = 2 gwei) = 2 gwei
        # ceiling = base_fee * 2 + priority
        assert tx["maxPriorityFeePerGas"] == 2 * GWEI
        assert tx["maxFeePerGas"] == 15 * GWEI * 2 + 2 * GWEI

    def test_priority_fee_folded_into_ceiling_is_capped(self):
        ctx = _make_ctx(signer=ADDR)
        # gas_price // 10 (10 gwei) exceeds the 2 gwei cap, so the priority fee
        # in the ceiling must be the cap, not the raw gas_price // 10.
        tx = _build_tx(ctx, gas_price=100 * GWEI, block={"baseFeePerGas": 15 * GWEI})

        cap = Web3Context.DEFAULT_TRANSACTION_MAX_PRIORITY_FEE
        assert tx["maxPriorityFeePerGas"] == cap
        assert tx["maxFeePerGas"] == 15 * GWEI * 2 + cap

    def test_zero_base_fee_still_takes_the_eip1559_branch(self):
        ctx = _make_ctx(signer=ADDR)
        # base_fee 0 is falsy but not None: the branch keys on `is None`, so a
        # zero base fee collapses the ceiling to just the priority fee.
        tx = _build_tx(ctx, gas_price=20 * GWEI, block={"baseFeePerGas": 0})

        assert tx["maxFeePerGas"] == tx["maxPriorityFeePerGas"]

    def test_falls_back_to_gas_price_margin_without_base_fee(self):
        ctx = _make_ctx(signer=ADDR)
        # A pre-EIP-1559 block carries no baseFeePerGas key.
        tx = _build_tx(ctx, gas_price=20 * GWEI, block={})

        assert tx["maxFeePerGas"] == 20 * GWEI + (20 * GWEI * 25 // 100)

    def test_ceiling_clears_a_base_fee_that_the_old_formula_would_miss(self):
        # Regression guard: on Arbitrum-like fees the pre-fix ceiling
        # (gas_price + 25%) fell below a base fee that ticked up before
        # broadcast; the base-fee-relative ceiling clears it.
        ctx = _make_ctx(signer=ADDR)
        gas_price = 10_000_000  # 0.01 gwei, Arbitrum floor at read time
        tx = _build_tx(ctx, gas_price=gas_price, block={"baseFeePerGas": gas_price})

        bumped_base_fee = 15_000_000  # +50% by broadcast time
        old_ceiling = gas_price + gas_price * 25 // 100
        priority = gas_price // 10  # below the 2 gwei cap at this gas price
        assert old_ceiling < bumped_base_fee  # would have been rejected
        assert tx["maxFeePerGas"] == gas_price * 2 + priority  # exact new ceiling
        assert int(tx["maxFeePerGas"]) >= bumped_base_fee  # now clears it


# ── _handle_receipt ─────────────────────────────────────────────────────


class TestHandleReceipt:
    def test_successful_receipt_returned(self):
        ctx = _make_ctx(signer=ADDR)
        receipt = {"status": 1, "blockNumber": 100}
        result = ctx._handle_receipt(parse_tx_hash(b"\xaa" * 32), receipt)
        assert result is receipt

    @patch("ipor_fusion.core.context.get_revert_reason")
    def test_failed_receipt_raises_transaction_error(self, mock_get_reason):
        ctx = _make_ctx(signer=ADDR)
        mock_get_reason.return_value = 'Error("Insufficient balance")'

        tx_hash = parse_tx_hash(b"\xbb" * 32)
        receipt = {"status": 0, "blockNumber": 100}

        with pytest.raises(TransactionError) as exc_info:
            ctx._handle_receipt(tx_hash, receipt)

        assert exc_info.value.tx_hash == tx_hash
        assert exc_info.value.revert_reason == 'Error("Insufficient balance")'
        mock_get_reason.assert_called_once_with(ctx.rpc, tx_hash, receipt)

    @patch("ipor_fusion.core.context.get_revert_reason")
    def test_failed_receipt_with_no_revert_reason(self, mock_get_reason):
        ctx = _make_ctx(signer=ADDR)
        mock_get_reason.return_value = None

        tx_hash = parse_tx_hash(b"\xcc" * 32)
        receipt = {"status": 0, "blockNumber": 100}

        with pytest.raises(TransactionError):
            ctx._handle_receipt(tx_hash, receipt)


# ── send with failed receipt ────────────────────────────────────────────


class TestSendFailedReceipt:
    @patch("ipor_fusion.core.context.get_revert_reason")
    def test_send_raises_on_failed_transaction(self, mock_get_reason):
        mock_get_reason.return_value = "execution reverted"
        ctx = _sending_ctx()
        ctx.rpc.wait_for_receipt.return_value = {
            "status": 0,
            "blockNumber": 42,
        }

        with pytest.raises(TransactionError) as exc_info:
            ctx.send(TO_ADDR, b"\x01")
        assert exc_info.value.tx_hash == _posted_hash(ctx)


# ── send: transport failures ────────────────────────────────────────────


def _connection_error(reason: Exception) -> RequestsConnectionError:
    """How requests reports a urllib3 failure that exhausted its retries."""
    return RequestsConnectionError(MaxRetryError(None, "/", reason))


def _refused() -> RequestsConnectionError:
    return _connection_error(NewConnectionError(None, "Connection refused"))


def _dns_failure() -> RequestsConnectionError:
    return _connection_error(
        NameResolutionError("node.invalid", None, socket.gaierror(-2, "Name unknown"))
    )


def _reset() -> RequestsConnectionError:
    return RequestsConnectionError(ProtocolError("Connection aborted."))


def _node_error(message: str) -> RpcResponseError:
    return RpcResponseError(message, -32000, {"hint": "the node's own data"})


def _assert_rejected(
    rejection: TransactionRejected,
    error: RpcResponseError,
    *,
    tx_hash: str,
    nonce: int,
) -> None:
    """The rejection names the sent transaction and keeps the node's answer."""
    assert isinstance(rejection, RpcResponseError)
    assert rejection.__cause__ is error
    assert rejection.tx_hash == tx_hash
    assert rejection.nonce == nonce
    assert (rejection.message, rejection.code, rejection.data) == (
        error.message,
        error.code,
        error.data,
    )


# Each client's answer to a post of a transaction its pool already holds:
# Geth core/txpool/errors.go, Nethermind TxPoolErrorMessages.cs and Reth
# rpc-eth-types/src/error/mod.rs "already known"; Erigon txpoolcfg.go plus the
# prefix from rpc/jsonrpc/send_transaction.go; Besu RpcErrorType.java.
_ALREADY_KNOWN_ANSWERS = [
    "already known",
    "ALREADY_EXISTS: already known",
    "Known transaction",
]

_NEVER_LEFT = [ConnectTimeout, _refused, _dns_failure]

_MAYBE_SENT = [
    ReadTimeout,
    _reset,
    lambda: HTTPError("502 Bad Gateway"),
    ChunkedEncodingError,
    lambda: json.JSONDecodeError("Expecting value", "", 0),
    lambda: MalformedRpcResponseError("no result"),
    lambda: RpcTimeoutError("request timed out", -32000),
    lambda: TransactionNotFoundError("transaction not found"),
    lambda: OSError("socket closed"),
]


@patch("ipor_fusion.core.context.time.sleep")
class TestSendTransport:
    def test_waits_for_the_signed_hash(self, _sleep):
        ctx = _sending_ctx()
        ctx.send(TO_ADDR, b"\x01")
        ctx.rpc.wait_for_receipt.assert_called_once_with(
            _posted_hash(ctx), timeout_s=120.0
        )

    @pytest.mark.parametrize("timeout_s", [0, 15.5, 3600, float("inf")])
    def test_waits_as_long_as_the_context_was_told(self, _sleep, timeout_s):
        ctx = _sending_ctx(receipt_timeout_s=timeout_s)
        ctx.send(TO_ADDR, b"\x01")
        ctx.rpc.wait_for_receipt.assert_called_once_with(
            _posted_hash(ctx), timeout_s=timeout_s
        )

    def test_a_pinned_copy_waits_as_long_as_its_source(self, _sleep):
        ctx = _sending_ctx(receipt_timeout_s=7).at_block(99)
        ctx.send(TO_ADDR, b"\x01")
        ctx.rpc.wait_for_receipt.assert_called_once_with(_posted_hash(ctx), timeout_s=7)

    @pytest.mark.parametrize("never_left", _NEVER_LEFT)
    def test_repeats_a_post_that_never_left(self, sleep, never_left):
        ctx = _sending_ctx()
        post = ctx.rpc.send_raw_transaction
        post.side_effect = [never_left(), never_left(), HexBytes(bytes(32))]
        assert ctx.send(TO_ADDR, b"\x01") == {"status": 1}
        assert post.call_count == 3
        assert [c.args[0] for c in sleep.call_args_list] == [0.25, 0.5]

    @pytest.mark.parametrize("never_left", _NEVER_LEFT)
    def test_raises_the_transport_error_once_attempts_run_out(self, sleep, never_left):
        ctx = _sending_ctx()
        post = ctx.rpc.send_raw_transaction
        error = never_left()
        post.side_effect = error
        with pytest.raises(type(error)) as exc_info:
            ctx.send(TO_ADDR, b"\x01")
        assert exc_info.value is error
        assert post.call_count == 3
        assert [c.args[0] for c in sleep.call_args_list] == [0.25, 0.5]

    def test_a_retried_post_that_may_have_left_has_an_unknown_outcome(self, sleep):
        ctx = _sending_ctx()
        post = ctx.rpc.send_raw_transaction
        post.side_effect = [_refused(), ReadTimeout()]
        with pytest.raises(TransactionOutcomeUnknown):
            ctx.send(TO_ADDR, b"\x01")
        assert post.call_count == 2
        assert [c.args[0] for c in sleep.call_args_list] == [0.25]

    def test_a_rejection_after_a_refused_connection_carries_hash_and_nonce(self, sleep):
        ctx = _sending_ctx()
        post = ctx.rpc.send_raw_transaction
        error = _node_error("nonce too low")
        post.side_effect = [_refused(), error]
        with pytest.raises(TransactionRejected) as exc_info:
            ctx.send(TO_ADDR, b"\x01", nonce=41)
        _assert_rejected(exc_info.value, error, tx_hash=_posted_hash(ctx), nonce=41)
        assert post.call_count == 2
        assert [c.args[0] for c in sleep.call_args_list] == [0.25]

    @pytest.mark.parametrize("maybe_sent", _MAYBE_SENT)
    def test_a_post_that_may_have_left_has_an_unknown_outcome(self, sleep, maybe_sent):
        ctx = _sending_ctx()
        post = ctx.rpc.send_raw_transaction
        error = maybe_sent()
        post.side_effect = error
        with pytest.raises(TransactionOutcomeUnknown) as exc_info:
            ctx.send(TO_ADDR, b"\x01")
        assert exc_info.value.tx_hash == _posted_hash(ctx)
        assert exc_info.value.nonce == 0
        assert exc_info.value.__cause__ is error
        assert post.call_count == 1
        sleep.assert_not_called()

    def test_an_unknown_outcome_carries_the_given_nonce(self, _sleep):
        ctx = _sending_ctx()
        ctx.rpc.send_raw_transaction.side_effect = ReadTimeout()
        with pytest.raises(TransactionOutcomeUnknown) as exc_info:
            ctx.send(TO_ADDR, b"\x01", nonce=41)
        assert exc_info.value.nonce == 41
        ctx.rpc.get_transaction_count.assert_not_called()

    def test_a_rejected_post_carries_hash_and_nonce(self, _sleep):
        ctx = _sending_ctx()
        post = ctx.rpc.send_raw_transaction
        error = _node_error("nonce too low")
        post.side_effect = error
        with pytest.raises(TransactionRejected) as exc_info:
            ctx.send(TO_ADDR, b"\x01")
        _assert_rejected(exc_info.value, error, tx_hash=_posted_hash(ctx), nonce=0)
        assert post.call_count == 1
        ctx.rpc.wait_for_receipt.assert_not_called()

    def test_method_unavailable_propagates_unchanged(self, _sleep):
        ctx = _sending_ctx()
        post = ctx.rpc.send_raw_transaction
        error = RpcMethodUnavailableError(
            "the method eth_sendRawTransaction does not exist", -32601
        )
        post.side_effect = error
        with pytest.raises(RpcMethodUnavailableError) as exc_info:
            ctx.send(TO_ADDR, b"\x01")
        assert exc_info.value is error
        assert post.call_count == 1
        ctx.rpc.wait_for_receipt.assert_not_called()

    def test_a_receipt_wait_timeout_is_a_transaction_timeout(self, _sleep):
        ctx = _sending_ctx()
        ctx.rpc.wait_for_receipt.return_value = None
        with pytest.raises(TransactionTimeout) as exc_info:
            ctx.send(TO_ADDR, b"\x01")
        assert exc_info.value.tx_hash == _posted_hash(ctx)
        assert exc_info.value.nonce == 0

    @pytest.mark.parametrize(
        "failure",
        [*_MAYBE_SENT, _refused, lambda: RpcResponseError("internal error", -32000)],
    )
    def test_a_failed_receipt_poll_has_an_unknown_outcome(self, _sleep, failure):
        ctx = _sending_ctx()
        error = failure()
        ctx.rpc.wait_for_receipt.side_effect = error
        with pytest.raises(TransactionOutcomeUnknown) as exc_info:
            ctx.send(TO_ADDR, b"\x01")
        assert not isinstance(exc_info.value, TransactionTimeout)
        assert exc_info.value.tx_hash == _posted_hash(ctx)
        assert exc_info.value.nonce == 0
        assert exc_info.value.__cause__ is error

    @pytest.mark.parametrize("answer", _ALREADY_KNOWN_ANSWERS)
    def test_an_already_known_post_waits_for_the_receipt(self, sleep, answer):
        ctx = _sending_ctx()
        post = ctx.rpc.send_raw_transaction
        post.side_effect = _node_error(answer)
        assert ctx.send(TO_ADDR, b"\x01") == {"status": 1}
        ctx.rpc.wait_for_receipt.assert_called_once_with(
            _posted_hash(ctx), timeout_s=120.0
        )
        assert post.call_count == 1
        sleep.assert_not_called()

    @pytest.mark.parametrize(
        "answer",
        [
            lambda: _node_error("unknown transaction"),
            lambda: _node_error(
                "replacement transaction underpriced: fee too low to replace a "
                "known transaction"
            ),
            lambda: _node_error(
                "request timed out checking whether transaction is already known"
            ),
            lambda: _node_error("already known transaction pool is full"),
        ],
        ids=[
            "unknown-transaction",
            "replacement-underpriced",
            "embedded-phrase",
            "prefix-phrase",
        ],
    )
    def test_other_answers_are_not_already_known(self, _sleep, answer):
        ctx = _sending_ctx()
        error = answer()
        ctx.rpc.send_raw_transaction.side_effect = error
        with pytest.raises(TransactionRejected) as exc_info:
            ctx.send(TO_ADDR, b"\x01")
        _assert_rejected(exc_info.value, error, tx_hash=_posted_hash(ctx), nonce=0)
        ctx.rpc.wait_for_receipt.assert_not_called()

    def test_a_missing_method_is_never_already_known(self, _sleep):
        ctx = _sending_ctx()
        error = RpcMethodUnavailableError("already known", -32601)
        ctx.rpc.send_raw_transaction.side_effect = error
        with pytest.raises(RpcMethodUnavailableError) as exc_info:
            ctx.send(TO_ADDR, b"\x01")
        assert exc_info.value is error
        ctx.rpc.wait_for_receipt.assert_not_called()

    def test_a_receipt_wait_timeout_after_already_known_is_a_timeout(self, _sleep):
        ctx = _sending_ctx()
        ctx.rpc.send_raw_transaction.side_effect = _node_error("already known")
        ctx.rpc.wait_for_receipt.return_value = None
        with pytest.raises(TransactionTimeout) as exc_info:
            ctx.send(TO_ADDR, b"\x01")
        assert exc_info.value.tx_hash == _posted_hash(ctx)

    def test_a_resend_after_a_lost_response_returns_the_receipt(self, _sleep):
        ctx = _sending_ctx()
        post = ctx.rpc.send_raw_transaction
        post.side_effect = [ReadTimeout(), _node_error("already known")]
        with pytest.raises(TransactionOutcomeUnknown) as exc_info:
            ctx.send(TO_ADDR, b"\x01")
        lost = exc_info.value

        # The mocked fees do not move, so the resend signs the same bytes. After
        # a fee move it would not, and a node still holding the first would
        # answer "replacement transaction underpriced".
        assert ctx.send(TO_ADDR, b"\x01", nonce=lost.nonce) == {"status": 1}
        first, resent = (c.args[0] for c in post.call_args_list)
        assert resent == first
        ctx.rpc.wait_for_receipt.assert_called_once_with(lost.tx_hash, timeout_s=120.0)


@pytest.mark.parametrize(
    "error",
    [
        RequestsConnectionError(),
        _reset(),
        _connection_error(SSLError("handshake")),
        ReadTimeout(),
        ChunkedEncodingError(),
    ],
)
def test_a_connection_may_have_been_made(error):
    assert not _no_connection_made(error)


@pytest.mark.parametrize("never_left", _NEVER_LEFT)
def test_no_connection_was_made(never_left):
    assert _no_connection_made(never_left())


@contextmanager
def _refusing_port() -> Generator[int]:
    """A local port that refuses connections: bound, never listening, so no
    other process can take it while the test runs."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        yield probe.getsockname()[1]


def test_a_refused_connection_is_no_connection_made():
    """Pins the requests/urllib3 mapping `_no_connection_made` relies on."""
    session = requests.Session()
    session.trust_env = False  # a proxy from the environment would answer instead
    with _refusing_port() as port, pytest.raises(RequestsConnectionError) as exc_info:
        session.post(f"http://127.0.0.1:{port}", timeout=5)
    assert _no_connection_made(exc_info.value)


@pytest.fixture
def _no_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)


_TX_HASH = parse_tx_hash(b"\xee" * 32)


@pytest.mark.usefixtures("_no_proxy")
@patch("ipor_fusion.core.context.time.sleep")
@patch.object(
    requests.Session, "post", autospec=True, side_effect=requests.Session.post
)
def test_a_refused_post_is_repeated_then_raised_through_http(posts, _sleep):
    with _refusing_port() as port, pytest.raises(RequestsConnectionError):
        ctx = Web3Context(RpcClient(f"http://127.0.0.1:{port}"), ChainId(1))
        ctx._post_raw_transaction(b"\xf8", _TX_HASH, Nonce(0))
    assert posts.call_count == 3


@pytest.mark.parametrize(
    ("code", "message", "raised"),
    [
        (-32000, "nonce too low", TransactionRejected),
        (
            -32000,
            "replacement: too low to replace a known transaction",
            TransactionRejected,
        ),
        (-32000, "request timed out", TransactionOutcomeUnknown),
        (-32000, "transaction not found", TransactionOutcomeUnknown),
        (-32601, "method not found", RpcMethodUnavailableError),
        (-32601, "not found: check for already known", RpcMethodUnavailableError),
    ],
)
def test_a_post_error_answer_through_http(code, message, raised):
    with (
        answering(error({"code": code, "message": message})) as seen,
        pytest.raises(raised) as exc_info,
    ):
        _wired_ctx()._post_raw_transaction(b"\xf8", _TX_HASH, Nonce(0))
    assert type(exc_info.value) is raised
    assert len(seen) == 1


class TestGetStorageAt:
    def test_delegates_with_default_block(self):
        ctx = _make_ctx()
        slot_value = HexBytes(b"\x00" * 31 + b"\x2a")
        ctx.rpc.get_storage_at.return_value = slot_value

        result = ctx.get_storage_at(ADDR, 0x1234)

        assert result == slot_value
        ctx.rpc.get_storage_at.assert_called_once_with(ADDR, 0x1234, "latest")

    def test_honors_explicit_block(self):
        ctx = _make_ctx()
        ctx.rpc.get_storage_at.return_value = HexBytes(b"\x00" * 32)

        ctx.get_storage_at(ADDR, 7, block=123)

        ctx.rpc.get_storage_at.assert_called_once_with(ADDR, 7, 123)


# ── build_transaction / estimate_gas preview (item 4) ───────────────────────


class TestPreview:
    def test_build_transaction_returns_tx_without_sending(self):
        ctx = _make_ctx(signer=ADDR)
        rpc = ctx.rpc
        rpc.get_transaction_count.return_value = 7
        rpc.gas_price.return_value = 20 * GWEI
        rpc.get_block.return_value = {"baseFeePerGas": 15 * GWEI}
        rpc.estimate_gas.return_value = 21000

        tx = ctx.build_transaction(TO_ADDR, b"\x01\x02")

        # Same dict send() would submit — including the base-fee-relative ceiling.
        assert tx["to"] == TO_ADDR
        assert tx["from"] == ADDR
        assert tx["nonce"] == 7
        assert tx["maxFeePerGas"] == 15 * GWEI * 2 + 2 * GWEI
        assert tx["gas"] == int(1.25 * 21000)
        # from/to/data reach estimate_gas intact (0x-prefixed calldata).
        rpc.estimate_gas.assert_called_once_with(
            {"to": TO_ADDR, "from": ADDR, "data": "0x0102"}, "latest"
        )
        rpc.get_transaction_count.assert_called_once_with(ADDR, "latest")
        rpc.get_block.assert_called_once_with("latest")
        rpc.send_raw_transaction.assert_not_called()

    def test_build_transaction_pins_nonce_base_fee_and_estimate_to_block(self):
        # A pinned build reads nonce, base fee and gas at the same block, and
        # ignores default_block: only the explicit argument pins it.
        ctx = _make_ctx(signer=ADDR).at_block(99)
        rpc = ctx.rpc
        rpc.get_transaction_count.return_value = 3
        rpc.gas_price.return_value = 20 * GWEI
        rpc.get_block.return_value = {"baseFeePerGas": 15 * GWEI}
        rpc.estimate_gas.return_value = 21000

        tx = ctx.build_transaction(TO_ADDR, b"\x01\x02", block=123)

        assert tx["nonce"] == 3
        rpc.get_transaction_count.assert_called_once_with(ADDR, 123)
        rpc.get_block.assert_called_once_with(123)
        rpc.estimate_gas.assert_called_once_with(
            {"to": TO_ADDR, "from": ADDR, "data": "0x0102"}, 123
        )

    def test_build_transaction_ignores_default_block(self):
        ctx = _make_ctx(signer=ADDR).at_block(99)
        _build_tx(ctx, gas_price=20 * GWEI, block={"baseFeePerGas": 15 * GWEI})
        ctx.rpc.get_transaction_count.assert_called_once_with(ADDR, "latest")
        ctx.rpc.get_block.assert_called_once_with("latest")

    def test_build_transaction_takes_a_given_nonce_without_reading_it(self):
        ctx = _make_ctx(signer=ADDR)
        rpc = ctx.rpc
        rpc.gas_price.return_value = 20 * GWEI
        rpc.get_block.return_value = {"baseFeePerGas": 15 * GWEI}
        rpc.estimate_gas.return_value = 21000

        tx = ctx.build_transaction(TO_ADDR, b"\x01\x02", block=123, nonce=0)

        assert tx["nonce"] == 0
        rpc.get_transaction_count.assert_not_called()
        rpc.get_block.assert_called_once_with(123)

    def test_build_transaction_rejects_a_negative_nonce_before_any_read(self):
        ctx = _make_ctx(signer=ADDR)
        with pytest.raises(ValueError, match="nonce must be non-negative"):
            ctx.build_transaction(TO_ADDR, b"\x01\x02", nonce=-1)
        ctx.rpc.get_transaction_count.assert_not_called()
        ctx.rpc.estimate_gas.assert_not_called()

    def test_build_transaction_requires_signer(self):
        ctx = _make_ctx()  # no signer
        with pytest.raises(ValueError, match="Signer required"):
            ctx.build_transaction(TO_ADDR, b"\x01\x02")

    def test_build_transaction_propagates_revert(self):
        # Gas estimation executes the call, so a would-revert tx raises here too.
        # The earlier fee reads need real values for the path to reach it.
        ctx = _make_ctx(signer=ADDR)
        rpc = ctx.rpc
        rpc.get_transaction_count.return_value = 0
        rpc.gas_price.return_value = 20 * GWEI
        rpc.get_block.return_value = {"baseFeePerGas": 15 * GWEI}
        rpc.estimate_gas.side_effect = ValueError("execution reverted")
        with pytest.raises(ValueError, match="execution reverted"):
            ctx.build_transaction(TO_ADDR, b"\x01\x02")

    def test_estimate_gas_applies_multiplier(self):
        # A non-default multiplier proves the value is read from the ctx rather
        # than hardcoded.
        ctx = _make_ctx(signer=ADDR, gas_multiplier=2.0)
        ctx.rpc.estimate_gas.return_value = 21000

        assert ctx.estimate_gas(TO_ADDR, b"\x01\x02") == int(2.0 * 21000)
        ctx.rpc.estimate_gas.assert_called_once_with(
            {"to": TO_ADDR, "from": ADDR, "data": "0x0102"}, "latest"
        )
        # The cheap path skips the nonce / base-fee reads build_transaction makes.
        ctx.rpc.get_transaction_count.assert_not_called()
        ctx.rpc.get_block.assert_not_called()
        ctx.rpc.send_raw_transaction.assert_not_called()

    def test_estimate_gas_requires_signer(self):
        ctx = _make_ctx()  # no signer
        with pytest.raises(ValueError, match="Signer required"):
            ctx.estimate_gas(TO_ADDR, b"\x01\x02")

    def test_estimate_gas_propagates_revert(self):
        # A would-revert tx surfaces the underlying revert rather than a number.
        ctx = _make_ctx(signer=ADDR)
        ctx.rpc.estimate_gas.side_effect = ValueError("execution reverted")
        with pytest.raises(ValueError, match="execution reverted"):
            ctx.estimate_gas(TO_ADDR, b"\x01\x02")


class TestCallPreviewDelegation:
    def test_estimate_gas_delegates_to_ctx(self):
        ctx = MagicMock(spec=Web3Context)
        ctx.estimate_gas.return_value = 12345
        call = Call(to=TO_ADDR, data=b"\x01\x02")

        assert call.estimate_gas(ctx) == 12345
        ctx.estimate_gas.assert_called_once_with(TO_ADDR, b"\x01\x02", block="latest")

    def test_estimate_gas_forwards_the_pinned_block(self):
        ctx = MagicMock(spec=Web3Context)
        call = Call(to=TO_ADDR, data=b"\x01\x02")

        call.estimate_gas(ctx, block=77)
        ctx.estimate_gas.assert_called_once_with(TO_ADDR, b"\x01\x02", block=77)

    def test_build_transaction_delegates_to_ctx(self):
        ctx = MagicMock(spec=Web3Context)
        sentinel = {"gas": 1}
        ctx.build_transaction.return_value = sentinel
        call = Call(to=TO_ADDR, data=b"\x03")

        assert call.build_transaction(ctx) is sentinel
        ctx.build_transaction.assert_called_once_with(
            TO_ADDR, b"\x03", block="latest", nonce=None
        )

    def test_build_transaction_forwards_the_pinned_block_and_nonce(self):
        ctx = MagicMock(spec=Web3Context)
        call = Call(to=TO_ADDR, data=b"\x03")

        call.build_transaction(ctx, block=77, nonce=5)
        ctx.build_transaction.assert_called_once_with(
            TO_ADDR, b"\x03", block=77, nonce=5
        )

    def test_send_forwards_the_nonce(self):
        ctx = MagicMock(spec=Web3Context)
        call = Call(to=TO_ADDR, data=b"\x03")

        call.send(ctx, nonce=5)
        ctx.send.assert_called_once_with(TO_ADDR, b"\x03", nonce=5)


# ── get_logs through a LogSource ─────────────────────────────────────────

GRANTED = "0x" + "aa" * 32
REVOKED = "0x" + "bb" * 32


class TestLogSource:
    @staticmethod
    def _ctx(source):
        ctx = _make_ctx()
        ctx.rpc.block_number.return_value = 500
        ctx.log_source = source
        return ctx

    def test_a_topic0_filter_is_answered_by_the_source(self):
        source = MagicMock()
        source.get_logs.return_value = ["log"]
        ctx = self._ctx(source)
        with patch("ipor_fusion.core.context.get_logs_adaptive") as scan:
            assert ctx.get_logs(ADDR, [[GRANTED, REVOKED]]) == ["log"]
        source.get_logs.assert_called_once_with(1, ADDR, [GRANTED, REVOKED], 0, 500)
        scan.assert_not_called()

    def test_the_range_is_resolved_before_the_source_is_asked(self):
        source = MagicMock()
        source.get_logs.return_value = []
        ctx = self._ctx(source)
        ctx.get_logs(ADDR, [GRANTED], from_block=10, to_block=200)
        source.get_logs.assert_called_once_with(1, ADDR, [GRANTED], 10, 200)

    def test_an_unavailable_source_falls_back_to_the_rpc_scan(self):
        source = MagicMock()
        source.get_logs.side_effect = LogSourceUnavailable("index down")
        ctx = self._ctx(source)
        with patch(
            "ipor_fusion.core.context.get_logs_adaptive", return_value=["rpc"]
        ) as scan:
            assert ctx.get_logs(ADDR, [GRANTED]) == ["rpc"]
        assert scan.call_args.args[1:5] == (ADDR, [GRANTED], None, 500)

    def test_any_other_source_error_is_not_swallowed(self):
        source = MagicMock()
        source.get_logs.side_effect = KeyError("bug")
        ctx = self._ctx(source)
        with (
            patch("ipor_fusion.core.context.get_logs_adaptive") as scan,
            pytest.raises(KeyError),
        ):
            ctx.get_logs(ADDR, [GRANTED])
        scan.assert_not_called()

    def test_a_filter_past_topic0_skips_the_source(self):
        source = MagicMock()
        ctx = self._ctx(source)
        with patch("ipor_fusion.core.context.get_logs_adaptive", return_value=[]):
            ctx.get_logs(ADDR, [GRANTED, "0x" + "00" * 32])
        source.get_logs.assert_not_called()

    def test_without_a_source_the_rpc_scan_runs(self):
        ctx = self._ctx(None)
        with patch(
            "ipor_fusion.core.context.get_logs_adaptive", return_value=[]
        ) as scan:
            ctx.get_logs(ADDR, [GRANTED])
        scan.assert_called_once()


class TestPinnedContext:
    def test_at_block_pins_block_reads_without_touching_the_original(self):
        rpc = MagicMock()
        rpc.get_block.side_effect = lambda block: {"number": block}
        ctx = Web3Context(rpc, ChainId(1))
        pinned = ctx.at_block(123)

        assert pinned.get_block()["number"] == 123
        assert ctx.get_block()["number"] == "latest"
        assert ctx.default_block == "latest"
        assert pinned.rpc is ctx.rpc

    def test_call_pins_one_read_and_keeps_the_two_argument_default(self):
        ctx = MagicMock()
        ctx.call.return_value = encode(["uint256"], [7])
        call = Call(to=ADDR, data=b"\x01", output_types=["uint256"])

        assert call.call(ctx) == 7
        assert ctx.call.call_args.args == (ADDR, b"\x01")
        call.call(ctx, block=55)
        assert ctx.call.call_args.args == (ADDR, b"\x01", 55)


class _Node:
    """Answers every request after a moment and keeps the peak in flight."""

    def __init__(self) -> None:
        self.peak = 0
        self._in_flight = 0
        self._lock = threading.Lock()

    def __call__(self, request: dict[str, object]) -> object:
        with self._lock:
            self._in_flight += 1
            self.peak = max(self.peak, self._in_flight)
        time.sleep(0.02)
        with self._lock:
            self._in_flight -= 1
        return result("0x1")(request)


class TestConcurrencyLimit:
    @staticmethod
    def _peak(limit: int | InFlightLimit | None, contexts: int = 1) -> int:
        node = _Node()
        with answering(node):
            built = [
                Web3Context.from_url(URL, max_concurrent_requests=limit)
                for _ in range(contexts)
            ]
            with ThreadPoolExecutor(16) as pool:
                list(
                    pool.map(
                        lambda i: built[i % contexts].rpc.block_number(), range(48)
                    )
                )
        return node.peak

    def test_requests_in_flight_never_exceed_the_limit(self):
        assert 1 < self._peak(3) <= 3

    def test_none_leaves_requests_unbounded(self):
        assert self._peak(None) > 3

    def test_contexts_sharing_a_limit_stay_within_it_together(self):
        assert 1 < self._peak(InFlightLimit(3), contexts=4) <= 3

    def test_a_failed_request_releases_its_slot(self):
        ctx = Web3Context(RpcClient(URL, slots=InFlightLimit(1)), ChainId(1))
        with answering(lambda _request: b"not JSON"):
            with pytest.raises(MalformedRpcResponseError):
                ctx.rpc.block_number()
        with (
            answering(MagicMock(side_effect=OSError("dropped"))),
            pytest.raises(OSError, match="dropped"),
        ):
            ctx.rpc.block_number()
        with answering(result("0x1")):
            assert ctx.rpc.block_number() == 1

    def test_a_limit_below_one_is_rejected(self):
        with pytest.raises(ValueError, match="at least 1"):
            Web3Context.from_url(URL, max_concurrent_requests=0)
        with pytest.raises(ValueError, match="at least 1"):
            InFlightLimit(0)
