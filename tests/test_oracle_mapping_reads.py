"""Failed and unrenderable reads of the oracle mapping."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast
from unittest.mock import MagicMock, patch

import pytest
import requests
from _oracle_mapping_fake import FakeReader, FakeVault, addr, chainlink_asset
from eth_abi import encode
from eth_abi.exceptions import DecodingError
from eth_utils import function_signature_to_4byte_selector
from hypothesis import example, given, settings
from hypothesis import strategies as st

from ipor_fusion.errors import ContractRevertError, RpcResponseError
from ipor_fusion.readers import oracle_mapping as om
from ipor_fusion.types import MAX_UINT256, Price

# 9999-12-31T23:59:59Z, the last second a datetime holds.
LAST_EPOCH = 253_402_300_799

ORACLE, VAULT, TOKEN, FEED = addr(0x99), addr(0xAA), addr(1), addr(0x11)
UNDERLYING = addr(2)

FAILURES = [
    requests.ConnectionError("no answer"),
    requests.Timeout("no answer"),
    RpcResponseError("rate limited", -32005),
]


def _selector(signature: str) -> bytes:
    return function_signature_to_4byte_selector(signature)


def _chain_ctx(failing: tuple[str, str] | None, failure: Exception) -> MagicMock:
    """A manager pricing ``TOKEN`` with a plain aggregator ``FEED``; any other
    getter reverts, and the ``failing`` ``(contract, getter)`` raises ``failure``."""
    answers = {
        (ORACLE, "getConfiguredAssets()"): encode(["address[]"], [[TOKEN]]),
        (ORACLE, "getSourceOfAssetPrice(address)"): encode(["address"], [FEED]),
        (ORACLE, "getAssetPrice(address)"): encode(["uint256", "uint256"], [10**8, 8]),
        (TOKEN, "symbol()"): encode(["string"], ["USDC"]),
        (TOKEN, "decimals()"): encode(["uint256"], [6]),
        (UNDERLYING, "symbol()"): encode(["string"], ["WETH"]),
        (UNDERLYING, "decimals()"): encode(["uint256"], [18]),
        (FEED, "latestRoundData()"): encode(
            ["uint80", "int256", "uint256", "uint256", "uint80"],
            [1, 10**8, 1, 1, 1],
        ),
        (FEED, "decimals()"): encode(["uint8"], [8]),
        (FEED, "description()"): encode(["string"], ["USDC / USD"]),
        (FEED, "version()"): encode(["uint256"], [4]),
    }
    by_call = {(to, _selector(sig)): raw for (to, sig), raw in answers.items()}

    def call(to: str, data: bytes) -> bytes:
        if failing is not None and (to, data[:4]) == (
            failing[0],
            _selector(failing[1]),
        ):
            raise failure
        if (to, data[:4]) not in by_call:
            raise ContractRevertError("execution reverted")
        return by_call[(to, data[:4])]

    ctx = MagicMock()
    ctx.call.side_effect = call
    return ctx


def _build(ctx: MagicMock) -> om.OracleMapping:
    with patch.object(
        om, "PlasmaVault", return_value=FakeVault(ORACLE, UNDERLYING, "V")
    ):
        return om.build_oracle_mapping(ctx, VAULT, effective_block=1)


def test_all_reads_answered() -> None:
    (node,) = _build(_chain_ctx(None, FAILURES[0])).configured_assets

    assert (node.status, node.source_type) == ("resolved", om.TYPE_CHAINLINK)


def _resolve(reader: FakeReader, asset: str) -> om.OracleNode:
    return om.resolve_asset(cast(om.OracleMappingReader, reader), asset, 6)


def _detail(node: om.OracleNode) -> dict[str, object]:
    assert node.source_detail is not None
    return dict(node.source_detail)


@pytest.mark.parametrize("failure", FAILURES, ids=lambda e: type(e).__name__)
@pytest.mark.parametrize(
    "failing",
    [
        (ORACLE, "getSourceOfAssetPrice(address)"),
        (ORACLE, "getAssetPrice(address)"),
        (TOKEN, "symbol()"),
        (TOKEN, "decimals()"),
        (FEED, "ASSET_X()"),
        (FEED, "morphoOracle()"),
        (FEED, "vault()"),
        (FEED, "latestRoundData()"),
        (FEED, "description()"),
        (FEED, "decimals()"),
        (FEED, "aggregator()"),
    ],
)
def test_unanswered_read_makes_the_node_partial(
    failing: tuple[str, str], failure: Exception
) -> None:
    out = _build(_chain_ctx(failing, failure))

    (node,) = out.configured_assets
    assert (node.status, node.reason) == ("partial", "read_failed")
    assert node.source_type == om.TYPE_UNKNOWN
    assert out.status == "unresolved"
    assert out.unresolved == [node]


def test_unanswered_read_keeps_what_was_already_read() -> None:
    (node,) = _build(
        _chain_ctx((FEED, "latestRoundData()"), FAILURES[0])
    ).configured_assets

    assert (node.symbol, node.decimals, node.source) == ("USDC", 6, FEED)
    assert node.price is not None and node.price.raw == str(10**8)


@pytest.mark.parametrize("failure", FAILURES, ids=lambda e: type(e).__name__)
def test_unanswered_enumeration_is_not_an_empty_mapping(failure: Exception) -> None:
    with pytest.raises(type(failure)):
        _build(_chain_ctx((ORACLE, "getConfiguredAssets()"), failure))


@pytest.mark.parametrize("getter", ["symbol()", "decimals()"])
def test_unanswered_read_of_the_vault_asset_raises(getter: str) -> None:
    with pytest.raises(requests.ConnectionError):
        _build(_chain_ctx((UNDERLYING, getter), FAILURES[0]))


@pytest.mark.parametrize(
    "failure",
    [ContractRevertError("execution reverted"), DecodingError("garbage")],
    ids=lambda e: type(e).__name__,
)
def test_contract_answer_failure_still_reads_as_absent(failure: Exception) -> None:
    (node,) = _build(_chain_ctx((FEED, "description()"), failure)).configured_assets

    assert (node.status, node.source_type) == ("resolved", om.TYPE_CHAINLINK_STYLE)


def test_resolver_error_with_unanswered_metadata_keeps_the_mapping() -> None:
    ctx = _chain_ctx((TOKEN, "symbol()"), FAILURES[0])
    with patch.object(om, "resolve_asset", side_effect=RuntimeError("boom")):
        (node,) = _build(ctx).configured_assets

    assert (node.reason, node.symbol, node.decimals) == ("resolution_error", None, 6)


@pytest.mark.parametrize("epoch", [LAST_EPOCH + 1, 10**18, 2**63, MAX_UINT256])
def test_unrenderable_round_time_spoils_only_its_field(epoch: int) -> None:
    underlying, wrapper = addr(1), addr(2)
    reader = FakeReader()
    chainlink_asset(reader, underlying, addr(0x11), symbol="USDC")
    reader.feeds[addr(0x11)]["round"] = (1, 10**8, epoch, epoch, 1)
    reader.symbols[wrapper] = "w"
    reader.sources[wrapper] = addr(0x12)
    reader.prices[wrapper] = Price(asset=wrapper, amount=10**8, decimals=8)
    reader.feeds[addr(0x12)] = {"vault": addr(0x21)}
    reader.vaults[addr(0x21)] = {"asset": underlying, "decimals": 18, "rate": 1}

    node = _resolve(reader, wrapper)

    assert (node.status, node.source_type) == ("resolved", om.TYPE_ERC4626)
    detail = _detail(node.dependencies[0])
    assert detail["updated_at"] == epoch
    assert detail["updated_at_utc"] is None
    assert detail["started_at_utc"] is None


@settings(derandomize=True, max_examples=500)
@given(st.integers(min_value=0, max_value=MAX_UINT256))
@example(1)
@example(LAST_EPOCH)
@example(LAST_EPOCH + 1)
def test_round_time_twin_names_the_same_second_or_nothing(epoch: int) -> None:
    reader = FakeReader()
    chainlink_asset(reader, TOKEN, FEED, symbol="USDC")
    reader.feeds[FEED]["round"] = (1, 1, 0, epoch, 1)

    detail = _detail(_resolve(reader, TOKEN))

    twin = detail["updated_at_utc"]
    if 0 < epoch <= LAST_EPOCH:
        assert isinstance(twin, str)
        parsed = datetime.strptime(twin, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        assert int(parsed.timestamp()) == epoch
    else:
        assert twin is None


def _named_chain(name: bytes | Exception) -> MagicMock:
    """`_chain_ctx` with a vault whose ``name()`` answers or raises ``name``,
    read through the real wrapper."""
    ctx = _chain_ctx(None, RuntimeError("unused"))
    chain = ctx.call.side_effect
    vault = {
        _selector("getPriceOracleMiddleware()"): encode(["address"], [ORACLE]),
        _selector("asset()"): encode(["address"], [UNDERLYING]),
    }

    def call(to: str, data: bytes) -> bytes:
        if to != VAULT:
            return chain(to, data)
        if data[:4] != _selector("name()"):
            return vault[data[:4]]
        if isinstance(name, Exception):
            raise name
        return name

    ctx.call.side_effect = call
    return ctx


@pytest.mark.parametrize("failure", FAILURES, ids=type)
def test_an_unanswered_vault_name_is_not_a_vault_without_one(failure):
    with pytest.raises(type(failure)):
        om.build_oracle_mapping(_named_chain(failure), VAULT, effective_block=1)


@pytest.mark.parametrize(
    "answer",
    [
        ContractRevertError("execution reverted"),
        b"",
        b"MKR".ljust(32, b"\0"),
        encode(["bytes"], [b"\xff\xfe"]),
    ],
    ids=["reverts", "empty", "bytes32", "not-utf8"],
)
def test_a_vault_without_a_readable_name_has_none(answer):
    mapping = om.build_oracle_mapping(_named_chain(answer), VAULT, effective_block=1)

    assert mapping.vault_name is None
    assert mapping.configured_assets[0].asset == TOKEN


@settings(derandomize=True, max_examples=200, deadline=None)
@given(raw=st.binary(max_size=160))
@example(b"\xff" * 32)
def test_no_bytes_from_the_vault_name_fail_the_mapping(raw):
    mapping = om.build_oracle_mapping(_named_chain(raw), VAULT, effective_block=1)

    assert mapping.vault_name is None or isinstance(mapping.vault_name, str)
