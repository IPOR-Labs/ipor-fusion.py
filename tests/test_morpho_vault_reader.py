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
from collections.abc import Callable
from fractions import Fraction
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock
from urllib.error import HTTPError

import pytest
from _chain_recording import Replay
from _multicall import multicall_aware
from eth_abi import decode, encode
from eth_utils import function_signature_to_4byte_selector, keccak
from hexbytes import HexBytes
from hypothesis import given, settings
from hypothesis import strategies as st
from web3 import Web3
from web3.exceptions import BlockNotFound, ContractLogicError
from web3.types import BlockNumber, LogReceipt, Timestamp

from ipor_fusion import MorphoVaultNotFoundError, read_morpho_vault
from ipor_fusion.cache import NullCache
from ipor_fusion.cli.market_cmd import _print_vault_v1 as print_vault_v1
from ipor_fusion.cli.market_cmd import _print_vault_v2 as print_vault_v2
from ipor_fusion.core.context import Web3Context
from ipor_fusion.errors import BlockNotCanonicalError, LogScanError, MorphoApiError
from ipor_fusion.market_info import morpho_market_assets
from ipor_fusion.morpho_api import (
    VaultV1Info,
    VaultV2Info,
    decode_vault_v2_cap,
    fetch_market,
    fetch_vault,
    vault_v2_cap_type,
)
from ipor_fusion.readers.morpho import (
    MorphoMarket,
    MorphoMarketParams,
    accrue_interest,
    morpho_blue_market_id,
    to_assets_down,
)
from ipor_fusion.readers.morpho_vault_contracts import (
    CAP_ID_TOPIC,
    SET_IS_ALLOCATOR,
    SET_IS_SENTINEL,
    logged_accounts,
    logged_caps,
)
from ipor_fusion.types import (
    ZERO_ADDRESS,
    Amount,
    ChainId,
    Fee,
    Shares,
    parse_morpho_market_id,
)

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

    ctx = _replayed("vault_v1")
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


# ── Replayed vaults: what the reader assembles against what the vault reports ──

RECORDINGS = Path(__file__).parent / "fixtures" / "market_golden" / "chain"
STEAK_USDC = Web3.to_checksum_address("0xBEEF01735c132Ada46AA9aA4c54623cAA92A64CB")
YEARN_OG_V2 = Web3.to_checksum_address("0xB885F6d448dA7E2C642Ec31190B629E40E87B069")


def _replayed(
    name: str, fail: Callable[[str, bytes], bool] = lambda _to, _data: False
) -> Web3Context:
    """A context answering from a recording; a read ``fail`` matches reverts."""
    replay = Replay(RECORDINGS / f"{name}.json")

    def answer(to: str, data: bytes) -> bytes:
        if fail(to, data):
            raise ContractLogicError("execution reverted")
        return replay.call(to, data)

    web3 = MagicMock()
    web3.eth.get_block = replay.get_block
    ctx = Web3Context(web3=web3, chain_id=ChainId(1), cache=NullCache())
    ctx.call = multicall_aware(answer)
    setattr(ctx, "get_logs", replay.get_logs)  # noqa: B010
    return ctx


def _selector(signature: str) -> bytes:
    return function_signature_to_4byte_selector(signature)


def test_a_v1_allocation_sum_equals_the_total_assets_the_vault_reports() -> None:
    """MetaMorpho's totalAssets() sums each market's supply with the interest
    accrued to the block (MorphoBalancesLib); the reader must agree to the
    unit, which it did not while it read the supply as of the last update."""
    info = read_morpho_vault(_replayed("vault_v1"), STEAK_USDC)

    assert isinstance(info, VaultV1Info)
    assert sum(a.supply_assets for a in info.allocations) == info.total_assets


def test_a_v2_liquidity_never_exceeds_what_its_liquidity_adapter_holds() -> None:
    info = read_morpho_vault(_replayed("vault_v2"), YEARN_OG_V2)

    assert isinstance(info, VaultV2Info)
    assert info.liquidity_adapter is not None
    assert info.liquidity - info.idle_assets <= info.liquidity_adapter.assets


@pytest.mark.parametrize(
    ("name", "vault", "signature"),
    [
        ("vault_v2", YEARN_OG_V2, "isAllocator(address)"),
        ("vault_v1", STEAK_USDC, "isAllocator(address)"),
        ("vault_v2", YEARN_OG_V2, "decimals()"),
        ("vault_v1", STEAK_USDC, "decimals()"),
    ],
)
def test_a_read_the_snapshot_depends_on_fails_it_instead_of_dropping_data(
    name: str, vault: str, signature: str
) -> None:
    """A role check that reverts used to drop the account, and an asset's
    decimals that revert used to scale every amount by 10**0."""
    selector = _selector(signature)
    ctx = _replayed(name, lambda _to, data: bytes(data[:4]) == selector)

    with pytest.raises(ContractLogicError):
        read_morpho_vault(ctx, Web3.to_checksum_address(vault))


def test_a_public_allocator_with_only_a_fee_is_reported() -> None:
    fee_of = _selector("fee(address)")
    replay = Replay(RECORDINGS / "vault_v1.json")
    ctx = _replayed("vault_v1")
    allocator = Web3.to_checksum_address("0xfd32fA2ca22c76dD6E550706Ad913FC6CE91c75D")

    def answer(to: str, data: bytes) -> bytes:
        if to == allocator:  # a fee; no admin and no flow cap
            fee = 777 if bytes(data[:4]) == fee_of else 0
            return encode(["uint256", "uint256"], [fee, 0])
        if bytes(data[:4]) == _selector("isAllocator(address)"):
            (account,) = decode(["address"], bytes(data[4:]))
            granted = Web3.to_checksum_address(account) != allocator
            return encode(["bool"], [granted and replay.call(to, data) != bytes(32)])
        return replay.call(to, data)

    ctx.call = multicall_aware(answer)

    info = read_morpho_vault(ctx, STEAK_USDC)

    assert isinstance(info, VaultV1Info)
    assert allocator not in info.allocators
    assert info.public_allocator_flow_caps == {}
    assert info.public_allocator is not None
    assert info.public_allocator.fee_wei == 777


@pytest.mark.parametrize(
    ("asset_decimals", "assets_per_share", "expected"),
    [(0, Fraction(19, 10), 1.9), (6, Fraction(1_055_991_123, 10**9), 1.055991123)],
)
def test_a_v2_share_price_keeps_its_precision(
    asset_decimals: int, assets_per_share: Fraction, expected: float
) -> None:
    """convertToAssets rounds down to whole asset units: asked for one share
    of a 0-decimals asset worth 1.9 it answers 1."""
    replay = Replay(RECORDINGS / "vault_v2.json")
    convert = _selector("convertToAssets(uint256)")

    def answer(to: str, data: bytes) -> bytes:
        if bytes(data[:4]) == _selector("decimals()"):  # the vault's and its asset's
            return encode(["uint8"], [asset_decimals])
        if to == YEARN_OG_V2 and bytes(data[:4]) == convert:
            (shares,) = decode(["uint256"], bytes(data[4:]))
            return encode(["uint256"], [int(shares * assets_per_share)])
        return replay.call(to, data)

    ctx = _replayed("vault_v2")
    ctx.call = multicall_aware(answer)

    info = read_morpho_vault(ctx, YEARN_OG_V2)

    assert isinstance(info, VaultV2Info)
    assert info.share_price == pytest.approx(expected, rel=1e-12)


@pytest.mark.parametrize(
    ("name", "vault"), [("vault_v1", STEAK_USDC), ("vault_v2", YEARN_OG_V2)]
)
def test_every_read_of_a_snapshot_is_pinned_to_one_block(name: str, vault: str) -> None:
    """Read at "latest", a getter and a read after it could see different
    blocks; the snapshot resolves the block once and reads every eth_call
    there."""
    replay = Replay(RECORDINGS / f"{name}.json")
    answer = multicall_aware(replay.call)
    blocks: list[object] = []

    def eth_call(tx: dict[str, object], block_identifier: object) -> HexBytes:
        blocks.append(block_identifier)
        return answer(str(tx["to"]), bytes(tx["data"]))

    web3 = MagicMock()
    web3.eth.call = eth_call
    web3.eth.get_block = replay.get_block
    ctx = Web3Context(web3=web3, chain_id=ChainId(1), cache=NullCache())
    setattr(ctx, "get_logs", replay.get_logs)  # noqa: B010

    read_morpho_vault(ctx, Web3.to_checksum_address(vault))

    assert set(blocks) == {replay.block}


def test_an_idle_market_with_no_collateral_token_is_readable() -> None:
    """An idle market's collateral is the zero address, which answers
    nothing: its decimals cannot be required."""
    loan = Web3.to_checksum_address("0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48")

    def answer(to: str, data: bytes) -> bytes:
        if to != loan:
            return b""
        if bytes(data[:4]) == _selector("symbol()"):
            return encode(["string"], ["USDC"])
        return encode(["uint8"], [6])

    ctx = Web3Context(web3=MagicMock(), chain_id=ChainId(1), cache=NullCache())
    ctx.call = multicall_aware(answer)
    params = MorphoMarketParams(
        loan_token=loan,
        collateral_token=ZERO_ADDRESS,
        oracle=ZERO_ADDRESS,
        irm=ZERO_ADDRESS,
        lltv=0,
    )

    loan_asset, collateral_asset = morpho_market_assets(ctx, params)

    assert loan_asset == {"address": loan, "symbol": "USDC", "decimals": 6}
    assert collateral_asset == {"address": ZERO_ADDRESS, "symbol": "", "decimals": 0}


def _hash_pinned(
    replay: Replay, canonical: Callable[[int], bytes]
) -> tuple[Web3Context, list[object]]:
    """A context pinned to the recorded block's hash; ``canonical(n)`` is the
    hash of the block the chain holds at height ``n`` when it is asked."""
    answer = multicall_aware(replay.call)
    blocks: list[object] = []

    def eth_call(tx: dict[str, object], block_identifier: object) -> HexBytes:
        blocks.append(block_identifier)
        return answer(str(tx["to"]), bytes(tx["data"]))

    def get_block(block: object) -> dict[str, object]:
        header = replay.get_block()
        if isinstance(block, int):
            header["hash"] = canonical(block)
        return header

    web3 = MagicMock()
    web3.eth.call = eth_call
    web3.eth.get_block = get_block
    ctx = Web3Context(web3=web3, chain_id=ChainId(1), cache=NullCache())
    setattr(ctx, "get_logs", replay.get_logs)  # noqa: B010
    return ctx.at_block(replay.hash.to_0x_hex()), blocks


def test_a_snapshot_at_a_block_hash_calls_that_hash() -> None:
    """By hash, no reorg (not even A -> B -> A) can mix two blocks in what
    the calls read."""
    replay = Replay(RECORDINGS / "vault_v1.json")
    ctx, blocks = _hash_pinned(replay, lambda _n: replay.hash)

    read_morpho_vault(ctx, STEAK_USDC)

    assert set(blocks) == {replay.hash.to_0x_hex()}


def test_a_read_that_fails_because_its_block_left_the_chain_says_so() -> None:
    """The vault a reorg removed answers nothing: not a wrong address."""
    replay = Replay(RECORDINGS / "vault_v1.json")
    ctx, _ = _hash_pinned(replay, lambda _n: HexBytes(b"\x01" * 32))
    ctx.web3.eth.call = MagicMock(side_effect=ContractLogicError("reverted"))

    with pytest.raises(BlockNotCanonicalError) as raised:
        read_morpho_vault(ctx, STEAK_USDC)

    assert isinstance(raised.value.__cause__, ContractLogicError)


def test_bytes_shorter_than_a_block_hash_are_refused() -> None:
    """web3 would right-pad them into the hash of some other block."""
    replay = Replay(RECORDINGS / "vault_v1.json")
    ctx, _ = _hash_pinned(replay, lambda _n: replay.hash)

    with pytest.raises(ValueError, match="32 bytes, not 31"):
        read_morpho_vault(ctx.at_block(bytes(replay.hash)[:31]), STEAK_USDC)


def test_a_snapshot_whose_block_hash_is_reorged_out_raises() -> None:
    """Calls by hash and event scans by number would mix two blocks."""
    replay = Replay(RECORDINGS / "vault_v1.json")
    ctx, _ = _hash_pinned(replay, lambda _n: HexBytes(b"\x01" * 32))

    with pytest.raises(BlockNotCanonicalError, match="read again"):
        read_morpho_vault(ctx, STEAK_USDC)


@pytest.mark.parametrize(
    "spelling",
    [
        HexBytes.to_0x_hex,
        HexBytes.hex,
        lambda h: "0X" + h.hex().upper(),
        bytes,
    ],
    ids=["0x", "no-prefix", "0X-upper", "bytes"],
)
def test_every_spelling_of_a_block_hash_is_checked(
    spelling: Callable[[HexBytes], str | bytes],
) -> None:
    replay = Replay(RECORDINGS / "vault_v1.json")
    ctx, _ = _hash_pinned(replay, lambda _n: HexBytes(b"\x01" * 32))

    with pytest.raises(BlockNotCanonicalError):
        read_morpho_vault(ctx.at_block(spelling(replay.hash)), STEAK_USDC)


@pytest.mark.parametrize("missing", ["number", "hash"])
def test_a_pending_block_cannot_be_pinned(missing: str) -> None:
    replay = Replay(RECORDINGS / "vault_v1.json")
    ctx = _replayed("vault_v1")
    pending = {**replay.get_block(), missing: None}
    setattr(ctx.web3.eth, "get_block", lambda *_: pending)  # noqa: B010

    with pytest.raises(ValueError, match="pending block"):
        read_morpho_vault(ctx.at_block("pending"), STEAK_USDC)


@pytest.mark.parametrize("whose", ["vault", "asset"])
def test_decimals_a_uint8_cannot_hold_are_refused(whose: str) -> None:
    """An amount is never scaled by 10**400 a malformed token chose."""
    replay = Replay(RECORDINGS / "vault_v2.json")
    asset = Web3.to_checksum_address("0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48")
    target = YEARN_OG_V2 if whose == "vault" else asset

    def answer(to: str, data: bytes) -> bytes:
        if to == target and bytes(data[:4]) == _selector("decimals()"):
            return encode(["uint256"], [400])
        return replay.call(to, data)

    ctx = _replayed("vault_v2")
    ctx.call = multicall_aware(answer)

    with pytest.raises(ValueError, match="more than a uint8 holds"):
        read_morpho_vault(ctx, YEARN_OG_V2)


def test_an_adapter_whose_real_assets_revert_fails_the_read() -> None:
    """It used to show 0 assets while its liquidity still counted."""
    real_assets = _selector("realAssets()")
    ctx = _replayed("vault_v2", lambda _to, data: bytes(data[:4]) == real_assets)

    with pytest.raises(ContractLogicError):
        read_morpho_vault(ctx, YEARN_OG_V2)


@pytest.mark.parametrize(
    ("share_decimals", "asset_decimals", "price"),
    [
        (0, 6, 1.25),
        (18, 6, 1.25),
        (59, 6, 1.25),
        (70, 6, 1.25),
        (78, 6, 1.25),
        (77, 0, 1.0),  # 10**76 shares would be 0.1 share: 0 assets
        (60, 60, 1.25),  # 10**77 shares would be worth 1.25e77 > 2**256
        (255, 6, 0.0),  # 10**77 units are no asset unit: nothing to keep
        (0, 255, None),  # one share unit is worth more than a uint256 holds
    ],
)
def test_a_v2_share_price_stays_within_uint256(
    share_decimals: int, asset_decimals: int, price: float | None
) -> None:
    """10**(decimals + 18) shares, or the assets they are worth, would not
    always fit in a uint256: convertToAssets reverts on either. Where not even
    one share unit's worth fits, the vault cannot price a share either."""
    replay = Replay(RECORDINGS / "vault_v2.json")
    usdc = Web3.to_checksum_address("0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48")
    convert = _selector("convertToAssets(uint256)")
    exact = Fraction(str(1.25 if price is None else price or 1.25))

    def answer(to: str, data: bytes) -> bytes:
        if bytes(data[:4]) == _selector("decimals()") and to == YEARN_OG_V2:
            return encode(["uint8"], [share_decimals])
        if bytes(data[:4]) == _selector("decimals()") and to == usdc:
            return encode(["uint8"], [asset_decimals])
        if to == YEARN_OG_V2 and bytes(data[:4]) == convert:
            (shares,) = decode(["uint256"], bytes(data[4:]))
            assets = int(shares * exact * 10**asset_decimals // 10**share_decimals)
            if shares >= 2**256 or assets >= 2**256:
                raise ContractLogicError("panic: arithmetic overflow")
            return encode(["uint256"], [assets])
        return replay.call(to, data)

    ctx = _replayed("vault_v2")
    ctx.call = multicall_aware(answer)

    if price is None:
        with pytest.raises(ContractLogicError, match="overflow"):
            read_morpho_vault(ctx, YEARN_OG_V2)
        return
    info = read_morpho_vault(ctx, YEARN_OG_V2)

    assert isinstance(info, VaultV2Info)
    assert info.share_price == price


@PROPERTY
@given(
    supply=st.integers(0, 10**30),
    borrow_share=st.floats(0, 1),
    shares=st.integers(0, 10**36),
    fee=st.sampled_from([0, 1, 10**17, 25 * 10**16]),
    rate=st.integers(0, 10**11),
    elapsed=st.integers(0, 10 * 365 * 86_400),
)
def test_accrued_interest_keeps_liquidity_and_mints_the_fee_as_shares(
    supply: int, borrow_share: float, shares: int, fee: int, rate: int, elapsed: int
) -> None:
    """Accrual moves supply and borrow by the same interest, so liquidity is
    unchanged; it never shrinks either; and the fee recipient's new shares are
    worth the fee, rounded down to a whole share: never more, and short of it
    by less than one share is worth (Morpho mints them with toSharesDown)."""
    borrow = int(supply * borrow_share)
    market = MorphoMarket(
        total_supply_assets=Amount(supply),
        total_supply_shares=Shares(shares),
        total_borrow_assets=Amount(borrow),
        total_borrow_shares=Shares(borrow),
        last_update=Timestamp(1_000),
        fee=Fee(fee),
    )

    after = accrue_interest(market, rate, Timestamp(1_000 + elapsed))

    interest = after.total_borrow_assets - borrow
    assert interest >= 0
    assert after.total_supply_assets - after.total_borrow_assets == supply - borrow
    minted = after.total_supply_shares - shares
    fee_amount = interest * fee // 10**18
    worth = to_assets_down(minted, after.total_supply_assets, after.total_supply_shares)
    one_share = to_assets_down(1, after.total_supply_assets, after.total_supply_shares)
    assert worth <= fee_amount
    assert fee_amount - worth <= one_share + 1
    if elapsed == 0:
        assert after == market


def test_an_unprefixed_block_hash_is_called_with_its_0x() -> None:
    """web3 sends a hash without 0x to eth_call as is; RPCs refuse it."""
    replay = Replay(RECORDINGS / "vault_v1.json")
    ctx, blocks = _hash_pinned(replay, lambda _n: replay.hash)

    read_morpho_vault(ctx.at_block(replay.hash.hex()), STEAK_USDC)

    assert set(blocks) == {replay.hash.to_0x_hex()}


def test_short_hash_bytes_are_refused_before_any_request() -> None:
    """web3 would right-pad them and ask for another block's header."""
    ctx = _replayed("vault_v1")
    asked = MagicMock()
    setattr(ctx.web3.eth, "get_block", asked)  # noqa: B010

    with pytest.raises(ValueError, match="32 bytes, not 31"):
        read_morpho_vault(ctx.at_block(b"\x01" * 31), STEAK_USDC)

    asked.assert_not_called()


def test_a_snapshot_at_a_number_reorged_out_raises() -> None:
    """Read by number, a block that left the chain is still detected once
    the read is done."""
    replay = Replay(RECORDINGS / "vault_v1.json")
    headers = iter([replay.get_block(), {**replay.get_block(), "hash": b"\x01" * 32}])
    ctx = _replayed("vault_v1")
    setattr(ctx.web3.eth, "get_block", lambda *_: next(headers))  # noqa: B010

    with pytest.raises(BlockNotCanonicalError, match="read again"):
        read_morpho_vault(ctx.at_block(replay.block), STEAK_USDC)


def test_a_chain_shortened_below_the_snapshot_is_a_reorg() -> None:
    replay = Replay(RECORDINGS / "vault_v1.json")
    ctx, _ = _hash_pinned(replay, lambda _n: replay.hash)
    header = replay.get_block()

    def get_block(block: object) -> dict[str, object]:
        if isinstance(block, int):
            raise BlockNotFound(f"block {block} not found")
        return header

    setattr(ctx.web3.eth, "get_block", get_block)  # noqa: B010

    with pytest.raises(BlockNotCanonicalError):
        read_morpho_vault(ctx, STEAK_USDC)


def _without_events(name: str) -> Web3Context:
    """A replayed vault whose event scan cannot finish, as on a provider
    that caps eth_getLogs at a few thousand blocks."""
    ctx = _replayed(name)

    def get_logs(*_: object, **__: object) -> list[LogReceipt]:
        raise LogScanError(
            "eth_getLogs scan incomplete: over the budget",
            address=ZERO_ADDRESS,
            from_block=0,
            to_block=1,
        )

    setattr(ctx, "get_logs", get_logs)  # noqa: B010
    return ctx


@pytest.mark.parametrize(("name", "vault"), [("vault_v2", YEARN_OG_V2)])
def test_a_v2_without_its_events_keeps_every_cap_its_adapters_allocate_under(
    name: str, vault: str
) -> None:
    """The adapters' own getters name every cap holding an allocation: a cap
    id built wrong would read as all zeros and silently drop out."""
    full = read_morpho_vault(_replayed(name), Web3.to_checksum_address(vault))
    degraded = read_morpho_vault(_without_events(name), Web3.to_checksum_address(vault))

    assert isinstance(full, VaultV2Info) and isinstance(degraded, VaultV2Info)
    allocated = {c.cap_id for c in full.caps if c.allocation}
    assert allocated
    assert allocated <= {c.cap_id for c in degraded.caps}
    assert {c.cap_type for c in degraded.caps} == {"Adapter", "Collateral", "MarketV1"}
    assert all(c in full.caps for c in degraded.caps)
    assert degraded.event_scan_error is not None
    assert (degraded.allocators, degraded.sentinels) == ([], [])
    assert full.event_scan_error is None
    assert (degraded.total_assets, degraded.liquidity, degraded.adapters) == (
        full.total_assets,
        full.liquidity,
        full.adapters,
    )


def test_a_v1_without_its_events_keeps_everything_but_its_allocators() -> None:
    full = read_morpho_vault(_replayed("vault_v1"), STEAK_USDC)
    degraded = read_morpho_vault(_without_events("vault_v1"), STEAK_USDC)

    assert isinstance(full, VaultV1Info) and isinstance(degraded, VaultV1Info)
    assert full.allocators and degraded.allocators == []
    assert degraded.event_scan_error is not None and full.event_scan_error is None
    assert degraded.allocations == full.allocations
    assert degraded.public_allocator == full.public_allocator
    assert degraded.public_allocator_flow_caps == full.public_allocator_flow_caps


def test_an_adapter_that_lists_no_market_ids_never_fails_the_snapshot() -> None:
    """Caps derived from adapters only add to the events'."""
    market_ids = _selector("marketIds(uint256)")
    full = read_morpho_vault(_replayed("vault_v2"), YEARN_OG_V2)
    ctx = _replayed("vault_v2", lambda _to, data: bytes(data[:4]) == market_ids)

    info = read_morpho_vault(ctx, YEARN_OG_V2)

    assert isinstance(info, VaultV2Info) and isinstance(full, VaultV2Info)
    assert info.caps == full.caps


def test_the_cli_says_what_a_failed_event_scan_leaves_unknown(
    capsys: pytest.CaptureFixture[str],
) -> None:
    v1 = read_morpho_vault(_without_events("vault_v1"), STEAK_USDC)
    v2 = read_morpho_vault(_without_events("vault_v2"), YEARN_OG_V2)
    assert isinstance(v1, VaultV1Info) and isinstance(v2, VaultV2Info)

    print_vault_v1(v1, ChainId(1), None)
    print_vault_v2(v2, ChainId(1), None)
    out = capsys.readouterr().out

    assert "Status:           unknown (allocators could not be read)" in out
    assert "blocked (role not granted)" not in out
    assert "Caps: incomplete, only those the adapters allocate under" in out
    assert "(none)" not in out.split("Allocators")[1].split("\n")[1]
