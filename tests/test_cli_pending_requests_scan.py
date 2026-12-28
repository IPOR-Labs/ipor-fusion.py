"""`vault info` when the WithdrawRequestUpdated scan cannot complete: the
pending requests are reported as unknown (null), never as an empty queue."""

from unittest.mock import MagicMock, patch

import pytest
import requests
from _multicall import SequentialMulticall
from click.testing import CliRunner
from web3.exceptions import ContractLogicError

from ipor_fusion.cli.vault_info_view import (
    _print_pending_requests,
)
from ipor_fusion.core.withdraw_manager import AccountRequest
from ipor_fusion.errors import LogScanError
from ipor_fusion.mcp.models import WithdrawManagerDetails
from ipor_fusion.vault_data import VaultData
from ipor_fusion.vault_info import (
    _build_withdraw_manager_json,
)
from ipor_fusion.vault_managers import WithdrawManagerData, _fetch_withdraw_manager

WM = "0x6666666666666666666666666666666666666666"
USER = "0x7777777777777777777777777777777777777777"


def _wm_data(pending: list[AccountRequest] | None) -> WithdrawManagerData:
    return WithdrawManagerData(
        withdraw_window=3600,
        request_fee=0,
        withdraw_fee=0,
        shares_to_release=0,
        last_release_funds_timestamp=0,
        pending_requests=pending,
    )


def _vault_data(pending: list[AccountRequest] | None) -> MagicMock:
    data = MagicMock(spec=VaultData)
    data.withdraw_manager_data = _wm_data(pending)
    data.share_decimals = 18
    data.asset_decimals = 6
    data.asset_price_usd = None
    data.block_timestamp = 1_000
    return data


def _fetch(
    side_effect: BaseException | list[AccountRequest],
    *,
    reverting: tuple[str, ...] = (),
    failed: list[str] | None = None,
):
    vault = MagicMock()
    vault.read_withdraw_manager_address.return_value = WM
    wm = MagicMock()
    if isinstance(side_effect, BaseException):
        wm.read_pending_requests.side_effect = side_effect
    else:
        wm.read_pending_requests.return_value = side_effect
    for getter in reverting:
        getattr(wm, getter).return_value.call.side_effect = ContractLogicError("revert")
    with (
        patch("ipor_fusion.vault_managers.WithdrawManager", return_value=wm),
        patch("ipor_fusion.vault_managers.Multicall3", SequentialMulticall),
    ):
        return _fetch_withdraw_manager(
            MagicMock(), vault, failed if failed is not None else []
        )


def test_incomplete_scan_is_unknown_not_empty():
    error = LogScanError("timed out", address=WM, from_block=1, to_block=2)

    _, data = _fetch(error)

    assert data is not None
    assert data.pending_requests is None


def test_transport_failure_is_unknown():
    _, data = _fetch(requests.exceptions.HTTPError("413"))

    assert data is not None
    assert data.pending_requests is None


def test_completed_scan_keeps_requests():
    request = AccountRequest(
        account=USER,
        shares=5,
        end_withdraw_window_timestamp=2_000,
        can_withdraw=False,
    )

    _, data = _fetch([request])

    assert data is not None
    assert data.pending_requests == [request]


@pytest.mark.parametrize(
    ("getter", "field"),
    [
        ("get_withdraw_window", "withdraw_window"),
        ("get_shares_to_release", "shares_to_release"),
        ("get_last_release_funds_timestamp", "last_release_funds_timestamp"),
    ],
)
def test_a_getter_that_fails_is_reported_not_a_plain_zero(getter, field):
    failed: list[str] = []

    _, data = _fetch([], reverting=(getter,), failed=failed)

    assert getattr(data, field) == 0
    assert failed == [field]


def test_answered_getters_report_nothing():
    failed: list[str] = []

    _fetch([], failed=failed)

    assert failed == []


def test_json_reports_null_and_validates():
    result = _build_withdraw_manager_json(_vault_data(None))

    assert result is not None
    assert result["pending_requests"] is None
    assert result["total_pending_shares"] is None
    WithdrawManagerDetails.model_validate(result)


def test_json_keeps_an_empty_queue_distinct():
    result = _build_withdraw_manager_json(_vault_data([]))

    assert result is not None
    assert result["pending_requests"] == []
    total = result["total_pending_shares"]
    assert total is not None
    assert total["raw"] == 0


def test_text_output_says_unavailable():
    runner = CliRunner()
    with runner.isolation() as (out, _err, _in):
        _print_pending_requests(_vault_data(None))

    assert "unavailable" in out.getvalue().decode()
