"""`RpcClient` against web3, on the same bytes from the node.

Two properties: a well-formed answer decodes to what web3 returns, and a node's
error raises the class that stands for web3's. Where the SDK differs on purpose,
`DEVIATIONS` says so and pins both sides, so a web3 upgrade that changes its side
fails here too.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from _wire import URL, answering, error, result
from eth_utils import to_checksum_address
from hypothesis import example, given, settings
from hypothesis import strategies as st
from web3 import Web3, exceptions
from web3.middleware import ExtraDataToPOAMiddleware

from ipor_fusion import (
    BlockNotFoundError,
    ContractRevertError,
    PanicRevertError,
    RpcMethodUnavailableError,
    RpcResponseError,
    RpcTimeoutError,
    TransactionNotFoundError,
    parse_tx_hash,
)
from ipor_fusion.core.rpc import RpcClient

ADDRESS = to_checksum_address("0x" + "c1" * 20)
HASH = parse_tx_hash("0x" + "ab" * 32)
CALL: dict[str, Any] = {"to": ADDRESS, "data": b"\x01\x02\x03\x04"}


def _web3() -> Web3:
    """web3 as `Web3Context.from_url` sets it up, less the middleware that
    renames ``extraData``."""
    web3 = Web3(Web3.HTTPProvider(URL, exception_retry_configuration=None))
    web3.provider.global_ccip_read_enabled = False
    web3.middleware_onion.remove("validation")
    return web3


OLD = _web3()
NEW = RpcClient(URL)


def plain(value: object) -> object:
    """web3's AttributeDicts and tuples as the dicts and lists they stand for."""
    if hasattr(value, "items"):
        return {key: plain(item) for key, item in value.items()}  # pyright: ignore[reportAttributeAccessIssue]
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


# ── Generators ──────────────────────────────────────────────────────────


def _hex(size: int) -> st.SearchStrategy[str]:
    return st.binary(min_size=size, max_size=size).map(lambda raw: "0x" + raw.hex())


UINT256_MAX = 2**256 - 1
numbers = st.sampled_from([0, 1, UINT256_MAX]) | st.integers(0, UINT256_MAX)
quantities = numbers.map(hex)
hashes = _hex(32)
addresses = _hex(20)
data = st.binary(max_size=80).map(lambda raw: "0x" + raw.hex())
nullable_hashes = st.none() | hashes
nullable_quantities = st.none() | quantities

logs = st.fixed_dictionaries(
    {
        "address": addresses,
        "topics": st.lists(hashes, max_size=4),
        "data": data,
        "blockNumber": nullable_quantities,
        "blockHash": nullable_hashes,
        "transactionHash": nullable_hashes,
        "transactionIndex": nullable_quantities,
        "logIndex": quantities,
        "removed": st.booleans(),
    }
)
receipts = st.fixed_dictionaries(
    {
        "transactionHash": hashes,
        "transactionIndex": quantities,
        "blockHash": hashes,
        "blockNumber": quantities,
        "from": addresses,
        "to": st.none() | addresses,
        "contractAddress": st.none() | addresses,
        "cumulativeGasUsed": quantities,
        "gasUsed": quantities,
        "effectiveGasPrice": quantities,
        "logs": st.lists(logs, max_size=3),
        "logsBloom": _hex(256),
        "status": st.sampled_from(["0x0", "0x1"]),
        "type": quantities,
    },
    optional={
        "l1Fee": quantities,
        "blobGasPrice": quantities,
        "blobGasUsed": quantities,
    },
)
transactions = st.fixed_dictionaries(
    {
        "hash": hashes,
        "blockHash": nullable_hashes,
        "blockNumber": nullable_quantities,
        "transactionIndex": nullable_quantities,
        "from": addresses,
        "to": st.none() | addresses,
        "input": data,
        "value": quantities,
        "nonce": quantities,
        "gas": quantities,
        "gasPrice": quantities,
        "type": quantities,
        "v": quantities,
        "r": hashes,
        "s": hashes,
    },
    optional={
        "chainId": quantities,
        "maxFeePerGas": quantities,
        "maxPriorityFeePerGas": quantities,
        "maxFeePerBlobGas": quantities,
        "yParity": quantities,
        "standardV": nullable_quantities,
        "publicKey": st.none() | _hex(64),
        "raw": data,
        "data": data,
        "sourceHash": hashes,
    },
)
blocks = st.fixed_dictionaries(
    {
        "number": nullable_quantities,
        "hash": nullable_hashes,
        "parentHash": hashes,
        "timestamp": quantities,
        "gasLimit": quantities,
        "gasUsed": quantities,
        "size": quantities,
        "difficulty": quantities,
        "miner": addresses,
        "extraData": st.binary(max_size=32).map(lambda raw: "0x" + raw.hex()),
        "logsBloom": _hex(256),
        "mixHash": hashes,
        "nonce": st.none() | _hex(8),
        "sha3Uncles": hashes,
        "receiptsRoot": hashes,
        "stateRoot": hashes,
        "transactionsRoot": hashes,
        "transactions": st.lists(hashes, max_size=4),
        "uncles": st.lists(hashes, max_size=2),
    },
    optional={
        "baseFeePerGas": quantities,
        "totalDifficulty": quantities,
        "blobGasUsed": quantities,
        "excessBlobGas": quantities,
        "withdrawalsRoot": hashes,
        "parentBeaconBlockRoot": hashes,
        "requestsHash": hashes,
        "l1BlockNumber": quantities,
        "withdrawals": st.lists(
            st.fixed_dictionaries(
                {
                    "index": quantities,
                    "validatorIndex": quantities,
                    "address": addresses,
                    "amount": quantities,
                }
            ),
            max_size=2,
        ),
    },
)

Read = tuple[Callable[[Web3], object], Callable[[RpcClient], object]]


def _compare(read: Read, answer: object) -> None:
    """Both clients send the same request and return the same value."""
    old, new = read
    with answering(result(answer)) as seen:
        expected, actual = plain(old(OLD)), new(NEW)
    sent_old, sent_new = (
        {key: request[key] for key in ("jsonrpc", "method", "params")}
        for request in seen
    )
    assert sent_new == sent_old
    assert actual == expected
    assert type(actual) is type(expected)


# ── Well-formed answers ─────────────────────────────────────────────────

BLOCK_IDS = st.one_of(
    st.sampled_from(["latest", "earliest", "pending", "safe", "finalized"]),
    st.sampled_from([0, 2**64 - 1]) | st.integers(0, 2**64 - 1),
    hashes,
    hashes.map(lambda text: bytes.fromhex(text[2:])),
)


@given(answer=blocks, block=BLOCK_IDS)
@settings(max_examples=200, deadline=None)
def test_blocks_decode_alike(answer: object, block: Any):
    _compare((lambda w: w.eth.get_block(block), lambda c: c.get_block(block)), answer)


@given(answer=transactions)
@settings(max_examples=200, deadline=None)
def test_transactions_decode_alike(answer: object):
    _compare(
        (
            lambda w: w.eth.get_transaction(HASH),
            lambda c: c.get_transaction(HASH),
        ),
        answer,
    )


@given(answer=receipts)
@settings(max_examples=200, deadline=None)
def test_receipts_decode_alike(answer: object):
    _compare(
        (
            lambda w: w.eth.get_transaction_receipt(HASH),
            lambda c: c.get_transaction_receipt(HASH),
        ),
        answer,
    )


@given(
    answer=st.lists(logs, max_size=4),
    low=st.integers(0, 2**64),
    topics=st.lists(st.none() | hashes | st.lists(hashes, max_size=2), max_size=4),
)
@settings(max_examples=200, deadline=None)
def test_logs_decode_alike(answer: object, low: int, topics: list[Any]):
    window: Any = {"topics": topics, "fromBlock": low, "toBlock": low + 5}
    _compare(
        (
            lambda w: w.eth.get_logs({"address": ADDRESS, **window}),
            lambda c: c.get_logs({"address": [ADDRESS], **window}),
        ),
        answer,
    )


@given(
    answer=data,
    block=BLOCK_IDS,
    fields=st.fixed_dictionaries(
        {"to": st.just(ADDRESS), "data": st.binary(max_size=40)},
        optional={"from": st.just(ADDRESS), "value": numbers, "gas": numbers},
    ),
)
@settings(max_examples=200, deadline=None)
def test_calls_are_sent_and_decoded_alike(answer: object, block: Any, fields: Any):
    _compare(
        (lambda w: w.eth.call(fields, block), lambda c: c.call(fields, block)), answer
    )


@given(answer=data, block=BLOCK_IDS, slot=numbers)
@settings(max_examples=100, deadline=None)
def test_state_reads_decode_alike(answer: object, block: Any, slot: int):
    _compare(
        (
            lambda w: w.eth.get_code(ADDRESS, block),
            lambda c: c.get_code(ADDRESS, block),
        ),
        answer,
    )
    _compare(
        (
            lambda w: w.eth.get_storage_at(ADDRESS, slot, block),
            lambda c: c.get_storage_at(ADDRESS, slot, block),
        ),
        answer,
    )


@given(answer=quantities, block=BLOCK_IDS)
@settings(max_examples=100, deadline=None)
def test_quantities_decode_alike(answer: object, block: Any):
    reads: list[Read] = [
        (lambda w: w.eth.chain_id, lambda c: c.chain_id()),
        (lambda w: w.eth.block_number, lambda c: c.block_number()),
        (lambda w: w.eth.gas_price, lambda c: c.gas_price()),
        (
            lambda w: w.eth.estimate_gas(CALL, block),
            lambda c: c.estimate_gas(CALL, block),
        ),
        (
            lambda w: w.eth.get_transaction_count(ADDRESS, block),
            lambda c: c.get_transaction_count(ADDRESS, block),
        ),
    ]
    for read in reads:
        _compare(read, answer)


@given(answer=hashes, raw=st.binary(min_size=1, max_size=60))
@settings(max_examples=100, deadline=None)
def test_a_posted_transaction_is_sent_alike(answer: object, raw: bytes):
    _compare(
        (
            lambda w: w.eth.send_raw_transaction(raw),
            lambda c: c.send_raw_transaction(raw),
        ),
        answer,
    )


# ── Errors ──────────────────────────────────────────────────────────────

#: The class that stands for each web3 one; the most specific match counts.
STANDS_FOR: dict[type[Exception], type[Exception]] = {
    exceptions.ContractPanicError: PanicRevertError,
    exceptions.ContractCustomError: ContractRevertError,
    exceptions.OffchainLookup: ContractRevertError,
    exceptions.ContractLogicError: ContractRevertError,
    exceptions.MethodUnavailable: RpcMethodUnavailableError,
    exceptions.RequestTimedOut: RpcTimeoutError,
    exceptions.TransactionNotFound: TransactionNotFoundError,
    exceptions.BlockNotFound: BlockNotFoundError,
    exceptions.Web3RPCError: RpcResponseError,
}

READS: dict[str, Read] = {
    "eth_call": (lambda w: w.eth.call(CALL), lambda c: c.call(CALL, "latest")),
    "eth_estimateGas": (
        lambda w: w.eth.estimate_gas(CALL),
        lambda c: c.estimate_gas(CALL, "latest"),
    ),
    "eth_getCode": (
        lambda w: w.eth.get_code(ADDRESS),
        lambda c: c.get_code(ADDRESS, "latest"),
    ),
    "eth_getTransactionByHash": (
        lambda w: w.eth.get_transaction(HASH),
        lambda c: c.get_transaction(HASH),
    ),
    "eth_sendRawTransaction": (
        lambda w: w.eth.send_raw_transaction(b"\x01"),
        lambda c: c.send_raw_transaction(b"\x01"),
    ),
}
EXECUTING = ("eth_call", "eth_estimateGas")


def _raised(read: Callable[[], object]) -> Exception:
    try:
        value = read()
    except Exception as exc:
        return exc
    pytest.fail(f"returned {value!r}")


def _both(method: str, node_error: object) -> tuple[Exception, Exception]:
    old, new = READS[method]
    with answering(error(node_error)):
        return _raised(lambda: old(OLD)), _raised(lambda: new(NEW))


ERROR_STRING = (
    "0x08c379a0"
    + (32).to_bytes(32, "big").hex()
    + (4).to_bytes(32, "big").hex()
    + b"nope".ljust(32, b"\x00").hex()
)
PANICS = ("00", "01", "11", "12", "21", "22", "31", "32", "41", "51")
revert_data = st.one_of(
    st.just("0x"),
    st.just(ERROR_STRING),
    st.sampled_from(PANICS).map(lambda code: "0x4e487b71" + "00" * 31 + code),
    st.binary(min_size=4, max_size=100)
    .filter(lambda raw: raw[:4] not in (b"\x4e\x48\x7b\x71", b"\x55\x6f\x18\x30"))
    .map(lambda raw: "0x" + raw.hex()),
)
reverts = st.one_of(
    st.fixed_dictionaries(
        {
            "code": st.just(3),
            "message": st.sampled_from(
                ["execution reverted", "execution reverted: nope"]
            ),
            "data": revert_data,
        }
    ),
    st.fixed_dictionaries(
        {"code": st.just(-32000), "message": st.just("execution reverted")},
        optional={"data": revert_data},
    ),
)
#: Nothing here is a revert, and no ``data`` that web3 mistakes for one.
refusals = st.fixed_dictionaries(
    {
        "code": st.sampled_from([-32000, -32005, -32601, -32602, -32603, 429, 1]),
        "message": st.sampled_from(
            [
                "",
                "header not found",
                "transaction not found",
                "Request timed out",
                "rate limited",
                "nonce too low",
                "out of gas",
            ]
        )
        # The client reads the word in any casing as a revert, web3 does not.
        | st.text(max_size=20).filter(lambda text: "revert" not in text.lower()),
    }
)


@pytest.mark.parametrize("method", EXECUTING)
@given(node_error=reverts)
@settings(max_examples=150, deadline=None)
def test_a_revert_is_a_revert_to_both(method: str, node_error: dict[str, object]):
    old, new = _both(method, node_error)
    assert isinstance(old, exceptions.ContractLogicError)
    assert type(new) is STANDS_FOR[type(old)]
    assert isinstance(new, ContractRevertError)
    assert new.data == node_error.get("data")


@pytest.mark.parametrize("method", EXECUTING)
@pytest.mark.parametrize("word", ["revert", "REVERT", "Reverted"])
@given(before=st.text(max_size=8), after=st.text(max_size=8))
@settings(max_examples=25, deadline=None)
def test_a_message_that_says_revert_is_a_revert_to_the_client(
    method: str, word: str, before: str, after: str
):
    message = before + word + after
    _, new = _both(method, {"code": -32000, "message": message})
    assert type(new) is ContractRevertError
    assert new.data is None


@pytest.mark.parametrize("method", sorted(READS.keys() - set(EXECUTING)))
@given(node_error=reverts)
@settings(max_examples=50, deadline=None)
def test_only_a_method_that_runs_code_reverts(
    method: str, node_error: dict[str, object]
):
    old, new = _both(method, node_error)
    assert type(old) is exceptions.Web3RPCError
    assert type(new) is RpcResponseError


@pytest.mark.parametrize("method", sorted(READS))
@given(node_error=refusals)
@example(node_error={"code": -32601, "message": "transaction not found"})
@settings(max_examples=150, deadline=None)
def test_a_refusal_is_classed_alike(method: str, node_error: dict[str, object]):
    old, new = _both(method, node_error)
    if (
        node_error["message"] == "transaction not found"
        and node_error["code"] == -32601
    ):
        # Two classes fit; web3 takes the code, the client the message.
        assert type(old) is exceptions.MethodUnavailable
        assert type(new) is TransactionNotFoundError
        return
    assert type(new) is STANDS_FOR[type(old)]


def test_an_absent_block_or_transaction_is_not_found_to_both():
    block: Read = (lambda w: w.eth.get_block(7), lambda c: c.get_block(7))
    for old, new in (block, READS["eth_getTransactionByHash"]):
        with answering(result(None)):
            theirs, ours = _raised(lambda o=old: o(OLD)), _raised(lambda n=new: n(NEW))
        assert type(ours) is STANDS_FOR[type(theirs)]


#: name: (method, the node's error, web3's class, the client's class)
DEVIATIONS: dict[str, tuple[str, dict[str, object], type, type]] = {
    # web3 takes any error whose data is null or an object for a revert, so a
    # rate limit reads as "the contract has no such getter".
    "outage with object data": (
        "eth_call",
        {"code": -32005, "message": "rate limited", "data": {"allowed_rps": 1}},
        exceptions.ContractLogicError,
        RpcResponseError,
    ),
    "outage with null data": (
        "eth_call",
        {"code": -32005, "message": "rate limited", "data": None},
        exceptions.ContractLogicError,
        RpcResponseError,
    ),
    "outage with text data": (
        "eth_call",
        {"code": -32000, "message": "failed", "data": "connection refused"},
        exceptions.ContractCustomError,
        RpcResponseError,
    ),
    "panic code Solidity does not define": (
        "eth_call",
        {
            "code": 3,
            "message": "execution reverted",
            "data": "0x4e487b71" + "00" * 31 + "99",
        },
        KeyError,
        PanicRevertError,
    ),
    "malformed OffchainLookup": (
        "eth_call",
        {"code": 3, "message": "execution reverted", "data": "0x556f1830ffff"},
        Exception,
        ContractRevertError,
    ),
    "Besu's capital letter": (
        "eth_call",
        {"code": -32000, "message": "Execution reverted"},
        exceptions.Web3RPCError,
        ContractRevertError,
    ),
    "revm's wording": (
        "eth_estimateGas",
        {
            "code": -32603,
            "message": "Failed to call: InvalidTransaction(Revert(RevertError "
            "{ output: None }))",
        },
        exceptions.Web3RPCError,
        ContractRevertError,
    ),
    "Hardhat's wording": (
        "eth_call",
        {
            "code": -32603,
            "message": "VM Exception while processing transaction: reverted with "
            "custom error 'Nope()'",
        },
        exceptions.Web3RPCError,
        ContractRevertError,
    ),
}


@pytest.mark.parametrize("name", sorted(DEVIATIONS))
def test_deviations_from_web3(name: str):
    method, node_error, theirs, ours = DEVIATIONS[name]
    old, new = _both(method, node_error)
    assert isinstance(old, theirs)
    assert type(old) is not ours
    assert type(new) is ours


def test_a_long_extra_data_stays_in_its_field():
    """web3 rejects one over 32 bytes, or renames it under its middleware."""
    renaming = _web3()
    renaming.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    block = {
        "number": "0x1",
        "hash": HASH,
        "timestamp": "0x2",
        "extraData": "0x" + "ee" * 66,
    }
    with answering(result(block)):
        assert NEW.get_block(1)["extraData"] == b"\xee" * 66
        with pytest.raises(ValueError, match="extraData"):
            OLD.eth.get_block(1)
        renamed = plain(renaming.eth.get_block(1))
        assert isinstance(renamed, dict)
        assert renamed["proofOfAuthorityData"] == b"\xee" * 66
