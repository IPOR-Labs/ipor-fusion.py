"""Offline witness: pending shares cover only what a release at the timestamp
releases."""

from unittest.mock import MagicMock

from eth_abi import encode
from eth_utils import to_checksum_address

from ipor_fusion.core.withdraw_manager import WithdrawManager


def test_request_of_the_last_second_is_not_counted() -> None:
    account = to_checksum_address("0x" + "11" * 20)
    start, window = 999, 100
    ctx = MagicMock()
    ctx.get_block.return_value = {"timestamp": 1000, "number": 7}
    ctx.at_block.return_value = ctx
    ctx.get_logs.return_value = [
        {"data": encode(["address", "uint256", "uint32"], [account, 5, start + window])}
    ]
    answer = encode(
        ["uint256", "uint256", "bool", "uint256"], [5, start + window, False, window]
    )
    # aggregate3 of one successful call
    ctx.call.return_value = encode(["(bool,bytes)[]"], [[(True, answer)]])

    pending = WithdrawManager(account).read_pending_requests_info(ctx)

    assert (pending.shares, pending.timestamp) == (0, 999)
