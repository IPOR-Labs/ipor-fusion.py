"""The on-chain MetaMorpho / Vault V2 reader: event decoding, cap id data and
the paths the recorded goldens (`test_cli_market_golden.py`) do not take.

Properties, each checked against eth_abi + keccak directly, never the code
under test:

- a cap event's id data comes back exactly when it hashes to the cap id the
  event names, whatever the event kind, the id data and the cap value;
- `decode_vault_v2_cap` names a cap by the kind its id data opens with, and
  for a market cap returns the market parameters and the Morpho Blue id
  ``keccak256(abi.encode(loan, collateral, oracle, irm, lltv))``; any other
  bytes give ``Unknown`` and never raise;
- the accounts of the role events are those the logs index, once each.
"""

from __future__ import annotations

import json
import warnings
from io import BytesIO
from unittest.mock import MagicMock
from urllib.error import HTTPError

import pytest
from _multicall import multicall_aware
from eth_abi import encode
from eth_utils import keccak
from hexbytes import HexBytes
from hypothesis import given, settings
from hypothesis import strategies as st
from web3 import Web3
from web3.exceptions import ContractLogicError
from web3.types import BlockNumber, LogReceipt

from ipor_fusion import MorphoVaultNotFoundError, read_morpho_vault
from ipor_fusion.cache import NullCache
from ipor_fusion.core.context import Web3Context
from ipor_fusion.errors import MorphoApiError
from ipor_fusion.morpho_api import (
    decode_vault_v2_cap,
    fetch_market,
    fetch_vault,
    vault_v2_cap_type,
)
from ipor_fusion.readers.morpho import MorphoMarketParams, morpho_blue_market_id
from ipor_fusion.readers.morpho_vault_contracts import (
    CAP_ID_TOPIC,
    SET_IS_ALLOCATOR,
    SET_IS_SENTINEL,
    logged_accounts,
    logged_caps,
)
from ipor_fusion.types import Amount, ChainId, parse_morpho_market_id

PROPERTY = settings(max_examples=300, derandomize=True, deadline=None)

addresses = st.binary(min_size=20, max_size=20).map(
    lambda raw: Web3.to_checksum_address("0x" + raw.hex())
)
uint256 = st.one_of(st.sampled_from([0, 1, 2**256 - 1]), st.integers(0, 2**256 - 1))
id_data = st.one_of(
    st.binary(max_size=300),
    st.builds(lambda a: encode(["string", "address"], ["this", a]), addresses),
)
cap_topics = st.sampled_from(sorted(CAP_ID_TOPIC))


def _log(topics: list[bytes], data: bytes) -> LogReceipt:
    return {
        "address": Web3.to_checksum_address("0x" + "11" * 20),
        "topics": [HexBytes(t) for t in topics],
        "data": HexBytes(data),
        "blockNumber": BlockNumber(1),
        "logIndex": 0,
        "transactionHash": HexBytes(b"\0" * 32),
        "transactionIndex": 0,
        "blockHash": HexBytes(b"\0" * 32),
        "removed": False,
    }


def _cap_log(topic0: bytes, cap_id: bytes, data: bytes, sender: bytes) -> LogReceipt:
    # A decrease indexes its sender before the cap id.
    if CAP_ID_TOPIC[topic0] == 2:
        return _log([topic0, sender.rjust(32, b"\0"), cap_id], data)
    return _log([topic0, cap_id], data)


@PROPERTY
@given(
    topic0=cap_topics,
    data=id_data,
    cap=uint256,
    sender=st.binary(min_size=20, max_size=20),
    forged=st.booleans(),
)
def test_a_cap_event_yields_its_id_data_only_when_it_hashes_to_the_id(
    topic0: bytes, data: bytes, cap: int, sender: bytes, forged: bool
) -> None:
    cap_id = keccak(data)
    named = keccak(cap_id) if forged else cap_id
    log = _cap_log(topic0, named, encode(["bytes", "uint256"], [data, cap]), sender)

    assert logged_caps([log]) == ({} if forged else {cap_id: data})


@PROPERTY
@given(topic0=cap_topics, junk=st.binary(max_size=200))
def test_a_cap_event_whose_data_does_not_decode_is_dropped(
    topic0: bytes, junk: bytes
) -> None:
    log = _cap_log(topic0, keccak(junk), junk, b"\1" * 20)

    caps = logged_caps([log])

    assert all(keccak(value) == key for key, value in caps.items())


def test_events_other_than_cap_changes_are_ignored() -> None:
    data = encode(["string", "address"], ["this", "0x" + "22" * 20])
    payload = encode(["bytes", "uint256"], [data, 5])

    assert logged_caps([_log([SET_IS_ALLOCATOR, keccak(data)], payload)]) == {}
    assert logged_caps([_log([], payload)]) == {}


@PROPERTY
@given(
    adapter=addresses,
    loan=addresses,
    collateral=addresses,
    oracle=addresses,
    irm=addresses,
    lltv=uint256,
)
def test_a_market_cap_decodes_to_its_market_and_morpho_blue_id(
    adapter: str, loan: str, collateral: str, oracle: str, irm: str, lltv: int
) -> None:
    raw = encode(
        ["string", "address", "address", "address", "address", "address", "uint256"],
        ["this/marketParams", adapter, loan, collateral, oracle, irm, lltv],
    )
    expected_id = parse_morpho_market_id(
        keccak(
            encode(
                ["address", "address", "address", "address", "uint256"],
                [loan, collateral, oracle, irm, lltv],
            )
        )
    )

    cap = decode_vault_v2_cap(
        cap_id="0x" + keccak(raw).hex(),
        id_data="0x" + raw.hex(),
        absolute_cap=Amount(1),
        relative_cap_wad=2,
        allocation=Amount(3),
    )

    assert cap.cap_type == "MarketV1"
    assert (cap.loan_token, cap.collateral_token, cap.oracle, cap.irm, cap.lltv) == (
        loan,
        collateral,
        oracle,
        irm,
        lltv,
    )
    assert cap.market_id == expected_id
    params = MorphoMarketParams(
        loan_token=Web3.to_checksum_address(loan),
        collateral_token=Web3.to_checksum_address(collateral),
        oracle=Web3.to_checksum_address(oracle),
        irm=Web3.to_checksum_address(irm),
        lltv=lltv,
    )
    assert morpho_blue_market_id(params) == expected_id


@PROPERTY
@given(
    kind=st.one_of(
        st.sampled_from(["this", "collateralToken", "this/marketParams"]),
        st.text(max_size=40),
    ),
    target=addresses,
)
def test_a_cap_is_named_by_the_kind_its_id_data_opens_with(
    kind: str, target: str
) -> None:
    raw = encode(["string", "address"], [kind, target])
    expected = {
        "this": "Adapter",
        "collateralToken": "Collateral",
        "this/marketParams": "MarketV1",
    }.get(kind, "Unknown")

    assert vault_v2_cap_type("0x" + raw.hex()) == expected


@PROPERTY
@given(raw=st.binary(max_size=300))
def test_any_id_data_gets_a_kind_without_raising(raw: bytes) -> None:
    kind = vault_v2_cap_type("0x" + raw.hex())

    assert kind in {"Adapter", "Collateral", "MarketV1", "Unknown"}


@PROPERTY
@given(
    events=st.lists(
        st.tuples(
            st.sampled_from([SET_IS_ALLOCATOR, SET_IS_SENTINEL, keccak(b"Other()")]),
            addresses,
        ),
        max_size=20,
    )
)
def test_role_events_list_each_indexed_account_once_in_order(
    events: list[tuple[bytes, str]],
) -> None:
    logs = [
        _log([topic0, bytes.fromhex(account[2:]).rjust(32, b"\0")], b"")
        for topic0, account in events
    ]

    for topic0 in (SET_IS_ALLOCATOR, SET_IS_SENTINEL):
        expected = sorted({a for t, a in events if t == topic0})
        assert logged_accounts(logs, topic0) == expected


def test_an_address_that_is_no_morpho_vault_is_refused() -> None:
    def revert(to: str, data: bytes) -> bytes:
        raise ContractLogicError("execution reverted")

    ctx = Web3Context(web3=MagicMock(), chain_id=ChainId(1), cache=NullCache())
    ctx.call = multicall_aware(revert)

    with pytest.raises(MorphoVaultNotFoundError, match="neither a MetaMorpho V1"):
        read_morpho_vault(ctx, Web3.to_checksum_address("0x" + "33" * 20))


@pytest.mark.parametrize(
    ("call", "args"),
    [
        (fetch_vault, ("0x" + "33" * 20, 1)),
        (
            fetch_market,
            ("0x" + "44" * 32, 1),
        ),
    ],
)
def test_the_api_client_warns_and_reports_a_rejected_query(
    call, args, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = json.dumps(
        {"errors": [{"message": 'Cannot query field "admin" on type "X".'}]}
    ).encode()
    rejected = HTTPError(
        "https://example.invalid", 400, "Bad Request", {}, BytesIO(body)
    )
    monkeypatch.setattr(
        "ipor_fusion.morpho_api.urlopen", MagicMock(side_effect=rejected)
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(MorphoApiError) as raised:
            call(*args)

    assert any(issubclass(w.category, FutureWarning) for w in caught)
    assert str(raised.value) == (
        'Morpho API rejected the query (HTTP 400): Cannot query field "admin" '
        'on type "X".'
    )


def test_a_rejected_query_without_a_graphql_body_reports_the_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rejected = HTTPError(
        "https://example.invalid", 502, "Bad Gateway", {}, BytesIO(b"<html>")
    )
    monkeypatch.setattr(
        "ipor_fusion.morpho_api.urlopen", MagicMock(side_effect=rejected)
    )

    with pytest.warns(FutureWarning), pytest.raises(MorphoApiError) as raised:
        fetch_vault(Web3.to_checksum_address("0x" + "33" * 20), ChainId(1))

    assert str(raised.value) == "Morpho API rejected the query (HTTP 502): Bad Gateway"
