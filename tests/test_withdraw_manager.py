"""Unit tests for WithdrawManager — mocked context, no blockchain needed."""

from unittest.mock import MagicMock, patch

import pytest
from _multicall import decode_aggregate3, multicall_aware
from eth_abi import encode
from eth_typing import BlockNumber, ChecksumAddress
from web3 import Web3
from web3.exceptions import ContractLogicError, ContractPanicError
from web3.types import Timestamp

from ipor_fusion.core import PendingRequestsInfo
from ipor_fusion.core.context import Web3Context
from ipor_fusion.core.withdraw_manager import WithdrawManager, WithdrawRequestInfo
from ipor_fusion.errors import decode_custom_error
from ipor_fusion.types import Amount, ChainId, Fee, Period, Shares

FAKE_ADDRESS: ChecksumAddress = Web3.to_checksum_address(
    "0x0000000000000000000000000000000000000001"
)
FAKE_ACCOUNT: ChecksumAddress = Web3.to_checksum_address(
    "0x0000000000000000000000000000000000000002"
)


@pytest.fixture()
def ctx():
    mock = MagicMock()
    mock.at_block.return_value = mock
    return mock


@pytest.fixture()
def wm(ctx):
    return WithdrawManager(address=FAKE_ADDRESS)


# ── basic properties ─────────────────────────────────────────────────────────


def test_address_returns_configured_address(wm):
    assert wm.address == FAKE_ADDRESS


# ── request ──────────────────────────────────────────────────────────────────


def test_request(wm, ctx):
    ctx.send.return_value = {"status": 1}
    receipt = wm.request(Amount(1000)).send(ctx)
    ctx.send.assert_called_once()
    assert receipt == {"status": 1}


# ── request_shares ───────────────────────────────────────────────────────────


def test_request_shares(wm, ctx):
    ctx.send.return_value = {"status": 1}
    receipt = wm.request_shares(Shares(500)).send(ctx)
    ctx.send.assert_called_once()
    assert receipt == {"status": 1}


# ── update_withdraw_window ───────────────────────────────────────────────────


def test_update_withdraw_window(wm, ctx):
    ctx.send.return_value = {"status": 1}
    receipt = wm.update_withdraw_window(Period(3600)).send(ctx)
    ctx.send.assert_called_once()
    assert receipt == {"status": 1}


# ── update_plasma_vault_address ──────────────────────────────────────────────


def test_update_plasma_vault_address(wm, ctx):
    ctx.send.return_value = {"status": 1}
    new_vault = Web3.to_checksum_address("0x0000000000000000000000000000000000000099")
    receipt = wm.update_plasma_vault_address(new_vault).send(ctx)
    ctx.send.assert_called_once()
    assert receipt == {"status": 1}


# ── release_funds branches ───────────────────────────────────────────────────


def test_release_funds_no_args(wm, ctx):
    ctx.send.return_value = {"status": 1}
    receipt = wm.release_funds().send(ctx)
    ctx.send.assert_called_once()
    assert receipt == {"status": 1}


def test_release_funds_timestamp_only(wm, ctx):
    ctx.send.return_value = {"status": 1}
    receipt = wm.release_funds(timestamp=1000).send(ctx)
    ctx.send.assert_called_once()
    assert receipt == {"status": 1}


def test_release_funds_timestamp_and_shares(wm, ctx):
    ctx.send.return_value = {"status": 1}
    receipt = wm.release_funds(timestamp=1000, shares=Shares(500)).send(ctx)
    ctx.send.assert_called_once()
    assert receipt == {"status": 1}


def test_release_funds_shares_without_timestamp_raises(wm):
    with pytest.raises(ValueError, match="timestamp is required"):
        wm.release_funds(shares=Shares(500)).send(ctx)


@pytest.mark.parametrize("expected", [0, 500, 2**256 - 1])
def test_release_funds_with_expected_reserve(wm, expected):
    call = wm.release_funds(
        timestamp=1000,
        shares=Shares(500),
        expected_shares_to_release=Shares(expected),
    )
    # IWithdrawManagerReleaseFunds.releaseFunds
    selector = Web3.keccak(text="releaseFunds(uint256,uint256,uint256)")[:4]
    assert call.calldata == selector + encode(["uint256"] * 3, [1000, 500, expected])


@pytest.mark.parametrize(
    ("timestamp", "shares"), [(None, None), (1000, None), (None, Shares(500))]
)
@pytest.mark.parametrize("expected", [0, 500])
def test_release_funds_expected_reserve_needs_both_arguments(
    wm, timestamp, shares, expected
):
    with pytest.raises(ValueError, match="timestamp and shares are required"):
        wm.release_funds(timestamp, shares, expected_shares_to_release=Shares(expected))


def test_reserve_changed_revert_decodes_by_name():
    selector = Web3.keccak(
        text="WithdrawManagerSharesToReleaseChanged(uint256,uint256)"
    )[:4]
    payload = encode(["uint256", "uint256"], [1, 2])
    assert (
        decode_custom_error(selector, payload)
        == "WithdrawManagerSharesToReleaseChanged(1, 2)"
    )


# ── read-only getters ────────────────────────────────────────────────────────


def test_get_withdraw_window(wm, ctx):
    ctx.call.return_value = encode(["uint256"], [3600])
    result = wm.get_withdraw_window().call(ctx)
    assert result == Period(3600)


def test_get_last_release_funds_timestamp(wm, ctx):
    ctx.call.return_value = encode(["uint256"], [12345])
    result = wm.get_last_release_funds_timestamp().call(ctx)
    assert result == 12345


def test_get_shares_to_release(wm, ctx):
    ctx.call.return_value = encode(["uint256"], [999])
    result = wm.get_shares_to_release().call(ctx)
    assert result == Shares(999)


def test_get_request_fee(wm, ctx):
    ctx.call.return_value = encode(["uint256"], [50])
    result = wm.get_request_fee().call(ctx)
    assert result == Fee(50)


def test_get_withdraw_fee(wm, ctx):
    ctx.call.return_value = encode(["uint256"], [100])
    result = wm.get_withdraw_fee().call(ctx)
    assert result == Fee(100)


# ── request_info ─────────────────────────────────────────────────────────────


def test_request_info(wm, ctx):
    ctx.call.return_value = encode(
        ["uint256", "uint256", "bool", "uint256"],
        [1000, 2000, True, 3600],
    )
    info = wm.request_info(FAKE_ACCOUNT).call(ctx)
    assert isinstance(info, WithdrawRequestInfo)
    assert info.shares == 1000
    assert info.end_withdraw_window_timestamp == 2000
    assert info.can_withdraw is True
    assert info.withdraw_window_in_seconds == 3600


# ── get_pending_requests_info ────────────────────────────────────────────────


def _answer(raw: bytes):
    return multicall_aware(lambda _to, _data: raw)


def _raise(exc: Exception):
    def handler(_to: str, _data: bytes) -> bytes:
        raise exc

    return handler


def _event(account: str, amount: int, end_window: int) -> dict:
    """Build a fake log event with encoded data."""
    return {
        "data": encode(["address", "uint256", "uint32"], [account, amount, end_window])
    }


NOW = 1_000_000
WINDOW = 86_400
KEEPS_CAPS = Web3.keccak(text="vaultKeepsRequestCaps()")[:4]


def _requests(ctx, requests: list[tuple[int, int, int]]) -> None:
    """Fake chain at timestamp NOW with one request per (shares, start, window),
    served only by the context pinned to the read block."""
    accounts = {
        Web3.to_checksum_address("0x" + f"{index:02x}" * 20): (shares, start, window)
        for index, (shares, start, window) in enumerate(requests, 1)
    }

    def answer(_to: str, data: bytes) -> bytes:
        if data[:4] == KEEPS_CAPS:  # a manager without request caps
            raise ContractLogicError("execution reverted")
        account = Web3.to_checksum_address(data[-20:])
        shares, start, window = accounts[account]
        return encode(
            ["uint256", "uint256", "bool", "uint256"],
            [shares, start + window, False, window],
        )

    pinned = MagicMock()
    pinned.get_logs.return_value = [
        _event(account, shares, start + window)
        for account, (shares, start, window) in accounts.items()
    ]
    pinned.call.side_effect = multicall_aware(answer)
    ctx.get_block.return_value = {"timestamp": NOW, "number": 7}
    ctx.at_block.return_value = pinned
    ctx.call.side_effect = AssertionError("read on the unpinned context")


@pytest.mark.parametrize(
    ("start", "covered"),
    [
        (NOW - 600, True),
        (NOW - 2, True),
        (NOW - 1, False),
        (NOW, False),
        (NOW + 3600, False),
    ],
)
def test_pending_shares_are_those_started_before_the_timestamp(wm, ctx, start, covered):
    _requests(ctx, [(500, start, WINDOW)])

    pending = wm.read_pending_requests_info(ctx)

    assert pending.timestamp == NOW - 1
    assert pending.shares == Shares(500 if covered else 0)
    assert [r.shares for r in wm.read_pending_requests(ctx)] == [500]


@pytest.mark.parametrize(
    ("requests", "shares"),
    [
        ([], 0),
        ([(1, NOW - 600, WINDOW), (20, NOW - 1, WINDOW), (300, NOW, WINDOW)], 1),
        # A window raised past the request's end: the contract never releases it.
        ([(1, -1, NOW + 500), (20, NOW - 600, WINDOW)], 20),
        ([(1, 0, NOW + 500)], 1),
        ([(1, NOW - WINDOW, WINDOW), (20, NOW - WINDOW + 1, WINDOW)], 20),
    ],
    ids=[
        "none",
        "mixed",
        "window-longer-than-end",
        "window-equal-to-end",
        "ends-at-the-read-block",
    ],
)
def test_pending_shares_sum(wm, ctx, requests, shares):
    _requests(ctx, requests)

    pending = wm.read_pending_requests_info(ctx)

    assert pending == PendingRequestsInfo(Shares(shares), Timestamp(NOW - 1))


VAULT_OF_MANAGER = Web3.keccak(text="getPlasmaVaultAddress()")[:4]
REQUEST_CAP = Web3.keccak(text="getRequestCap(address)")[:4]
VAULT = Web3.to_checksum_address("0x" + "fe" * 20)


def _request_caps(ctx, *, keeps: bool | None, caps: list[int]) -> None:
    """Add request caps to the chain of `_requests`, in its order of accounts;
    ``keeps=None`` is a manager without the getter, which reverts."""
    pinned = ctx.at_block.return_value
    requests = pinned.call.side_effect

    def answer(to: str, data: bytes) -> bytes:
        if data[:4] == KEEPS_CAPS:
            if keeps is None:
                raise ContractLogicError("execution reverted")
            return encode(["bool"], [keeps])
        if data[:4] == VAULT_OF_MANAGER:
            return encode(["address"], [VAULT])
        if data[:4] == REQUEST_CAP:
            assert (to, keeps) == (VAULT, True)
            return encode(["uint256"], [caps[data[-1] - 1]])
        return requests(to, data)

    pinned.call.side_effect = multicall_aware(answer)


@pytest.mark.parametrize(
    ("keeps", "caps", "shares"),
    [
        # The first account sent its shares to the second, which requested them too.
        (True, [0, 100], 100),
        (True, [40, 100], 140),
        # A used-up request leaves its cap behind, above what is still requested.
        (True, [500, 500], 200),
        (False, [0, 0], 200),
        (None, [0, 0], 200),
    ],
    ids=["backing-left", "partly-backed", "cap-above-request", "not-kept", "older"],
)
def test_pending_shares_stop_at_the_request_cap(wm, ctx, keeps, caps, shares):
    _requests(ctx, [(100, NOW - 600, WINDOW), (100, NOW - 500, WINDOW)])
    _request_caps(ctx, keeps=keeps, caps=caps)

    pending = wm.read_pending_requests_info(ctx)

    assert pending.shares == Shares(shares)
    assert [r.shares for r in wm.read_pending_requests(ctx)] == [100, 100]


def test_an_unreadable_request_cap_raises(wm, ctx):
    _requests(ctx, [(100, NOW - 600, WINDOW)])
    _request_caps(ctx, keeps=True, caps=[])

    with pytest.raises(IndexError):
        wm.read_pending_requests_info(ctx)


@pytest.mark.parametrize(
    ("default", "resolved"),
    [
        (7, None),
        ("latest", None),
        ("safe", None),
        ("0x" + "ab" * 32, None),
        ("pending", "latest"),
    ],
)
def test_pending_requests_read_one_mined_block(wm, ctx, default, resolved):
    _requests(ctx, [(500, NOW - 600, WINDOW)])
    ctx.default_block = default

    wm.read_pending_requests_info(ctx)

    ctx.get_block.assert_called_once_with(resolved)
    ctx.at_block.assert_called_once_with(7)


def test_pending_requests_aggregates_active(wm, ctx):
    current_ts = 5000
    ctx.get_block.return_value = {"timestamp": current_ts, "number": 7}
    ctx.get_logs.return_value = [_event(FAKE_ACCOUNT, 100, current_ts + 1000)]
    ctx.call.side_effect = _answer(
        encode(
            ["uint256", "uint256", "bool", "uint256"],
            [200, current_ts + 500, True, 3600],
        )
    )

    pending = wm.read_pending_requests_info(ctx)
    assert pending.shares == Shares(200)
    assert pending.timestamp == current_ts - 1


def test_pending_requests_skips_expired_events(wm, ctx):
    current_ts = 5000
    ctx.get_block.return_value = {"timestamp": current_ts, "number": 7}
    ctx.get_logs.return_value = [_event(FAKE_ACCOUNT, 100, current_ts - 1)]

    pending = wm.read_pending_requests_info(ctx)
    assert pending.shares == Shares(0)
    assert pending.timestamp == current_ts - 1


def test_pending_requests_skips_zero_amount_events(wm, ctx):
    current_ts = 5000
    ctx.get_block.return_value = {"timestamp": current_ts, "number": 7}
    ctx.get_logs.return_value = [_event(FAKE_ACCOUNT, 0, current_ts + 1000)]

    pending = wm.read_pending_requests_info(ctx)
    assert pending.shares == Shares(0)


def test_pending_requests_deduplicates_accounts(wm, ctx):
    current_ts = 5000
    ctx.get_block.return_value = {"timestamp": current_ts, "number": 7}
    ctx.get_logs.return_value = [
        _event(FAKE_ACCOUNT, 100, current_ts + 1000),
        _event(FAKE_ACCOUNT, 200, current_ts + 2000),
    ]
    ctx.call.side_effect = _answer(
        encode(
            ["uint256", "uint256", "bool", "uint256"],
            [300, current_ts + 500, True, 3600],
        )
    )

    pending = wm.read_pending_requests_info(ctx)
    assert len(decode_aggregate3(ctx.call.call_args_list[0].args[1])) == 1
    assert pending.shares == Shares(300)


def test_pending_requests_handles_contract_panic(wm, ctx):
    current_ts = 5000
    ctx.get_block.return_value = {"timestamp": current_ts, "number": 7}
    ctx.get_logs.return_value = [_event(FAKE_ACCOUNT, 100, current_ts + 1000)]
    ctx.call.side_effect = multicall_aware(_raise(ContractPanicError("overflow")))

    pending = wm.read_pending_requests_info(ctx)
    assert pending.shares == Shares(0)
    assert pending.timestamp == current_ts - 1


def test_pending_requests_skips_expired_request_info(wm, ctx):
    current_ts = 5000
    ctx.get_block.return_value = {"timestamp": current_ts, "number": 7}
    ctx.get_logs.return_value = [_event(FAKE_ACCOUNT, 100, current_ts + 1000)]
    ctx.call.side_effect = _answer(
        encode(
            ["uint256", "uint256", "bool", "uint256"],
            [200, current_ts - 100, False, 3600],
        )
    )

    pending = wm.read_pending_requests_info(ctx)
    assert pending.shares == Shares(0)


def test_pending_requests_passes_from_block(wm, ctx):
    current_ts = 5000
    ctx.get_block.return_value = {"timestamp": current_ts, "number": 7}
    ctx.get_logs.return_value = []

    wm.read_pending_requests_info(ctx, from_block=BlockNumber(1234))
    call_kwargs = ctx.get_logs.call_args
    assert call_kwargs[1]["from_block"] == BlockNumber(1234)


def test_pending_requests_reads_every_account_in_one_batch(wm, ctx):
    current_ts = 5000
    other = Web3.to_checksum_address("0x" + "ab" * 20)
    ctx.get_block.return_value = {"timestamp": current_ts, "number": 7}
    ctx.get_logs.return_value = [
        _event(FAKE_ACCOUNT, 100, current_ts + 1000),
        _event(other, 100, current_ts + 1000),
    ]
    ctx.call.side_effect = _answer(
        encode(
            ["uint256", "uint256", "bool", "uint256"],
            [50, current_ts + 500, False, 3600],
        )
    )

    requests = wm.read_pending_requests(ctx)

    assert [r.account for r in requests] == [FAKE_ACCOUNT, other]
    assert ctx.call.call_count == 1
    ((_to, data), _kwargs) = ctx.call.call_args
    assert len(decode_aggregate3(data)) == 2


def test_pending_requests_non_panic_revert_propagates(wm, ctx):
    ctx.get_block.return_value = {"timestamp": 5000, "number": 7}
    ctx.get_logs.return_value = [_event(FAKE_ACCOUNT, 100, 6000)]
    ctx.call.side_effect = multicall_aware(_raise(ContractLogicError("boom")))

    with pytest.raises(ContractLogicError, match="boom"):
        wm.read_pending_requests(ctx)


def test_pending_requests_filter_by_the_pinned_block_time():
    """A request open at the pinned block but expired now is still pending in
    that historical read: the filter uses the pinned block's time."""
    web3 = MagicMock()
    web3.eth.get_block.side_effect = lambda block: {
        "timestamp": 100 if block == 123 else 200,
        "number": block,
    }
    pinned = Web3Context(web3, ChainId(1)).at_block(123)
    answer = encode(["uint256", "uint256", "bool", "uint256"], [7, 150, False, 3600])
    with (
        patch.object(
            Web3Context, "get_logs", return_value=[_event(FAKE_ACCOUNT, 7, 150)]
        ),
        patch.object(Web3Context, "call", side_effect=_answer(answer)),
    ):
        requests = WithdrawManager(address=FAKE_ADDRESS).read_pending_requests(pinned)
    assert [r.account for r in requests] == [FAKE_ACCOUNT]
