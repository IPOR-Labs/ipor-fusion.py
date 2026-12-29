"""A Morpho vault that claims a huge list is refused before any entry is asked for."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from itertools import islice
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from _chain_recording import Replay
from _multicall import multicall_aware
from eth_abi import encode
from eth_typing import ChecksumAddress
from eth_utils import function_signature_to_4byte_selector, to_checksum_address
from hypothesis import example, given, settings
from hypothesis import strategies as st

from ipor_fusion import Web3Context, read_morpho_vault
from ipor_fusion.cache import NullCache
from ipor_fusion.errors import ContractRevertError
from ipor_fusion.readers.morpho_vault import read_meta_morpho_v1, read_vault_v2
from ipor_fusion.readers.morpho_vault_contracts import MorphoVaultContract
from ipor_fusion.readers.morpho_vault_v2 import _Adapter, _adapter_caps
from ipor_fusion.types import MAX_UINT256, ChainId

RECORDINGS = Path(__file__).parent / "fixtures" / "market_golden" / "chain"
STEAK_USDC = to_checksum_address("0xBEEF01735c132Ada46AA9aA4c54623cAA92A64CB")
YEARN_OG_V2 = to_checksum_address("0xB885F6d448dA7E2C642Ec31190B629E40E87B069")

LIMIT = 1_000

Read = Callable[[Web3Context, ChecksumAddress], object]

# (recording, vault, length getter, entry getter, the builder of its Call, reader)
CASES = [
    pytest.param(
        "vault_v1",
        STEAK_USDC,
        "withdrawQueueLength()",
        "withdrawQueue(uint256)",
        "withdraw_queue",
        read,
        id=f"v1-{read.__name__}",
    )
    for read in (read_morpho_vault, read_meta_morpho_v1)
] + [
    pytest.param(
        "vault_v2",
        YEARN_OG_V2,
        "adaptersLength()",
        "adapters(uint256)",
        "address_at",
        read,
        id=f"v2-{read.__name__}",
    )
    for read in (read_morpho_vault, read_vault_v2)
]


class _Listing(Exception):
    """The reader sent its entry reads; the rest of the snapshot is not needed."""


def _entries_asked(
    recording: str,
    vault: ChecksumAddress,
    length_getter: str,
    entry_getter: str,
    builder: str,
    read: Read,
    length: int,
) -> int:
    """How many entry calls ``read`` builds for a vault claiming ``length``.

    Fails on the first one past the limit: an unbounded reader would otherwise
    build ``length`` calls before sending any.
    """
    replay = Replay(RECORDINGS / f"{recording}.json")
    claimed = function_signature_to_4byte_selector(length_getter)
    entry = function_signature_to_4byte_selector(entry_getter)

    def answer(to: str, data: bytes) -> bytes:
        if to == vault and data[:4] == claimed:
            return encode(["uint256"], [length])
        if to == vault and data[:4] == entry:
            raise _Listing
        return replay.call(to, data)

    rpc = MagicMock()
    rpc.get_block = replay.get_block
    ctx = Web3Context(rpc=rpc, chain_id=ChainId(1), cache=NullCache())
    ctx.call = multicall_aware(answer)
    setattr(ctx, "get_logs", replay.get_logs)  # noqa: B010

    built = 0
    original = getattr(MorphoVaultContract, builder)

    def counting(*args: object) -> object:
        nonlocal built
        built += 1
        assert built <= LIMIT, "built an entry call past the limit"
        return original(*args)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(MorphoVaultContract, builder, counting)
        with suppress(_Listing):
            read(ctx, vault)
    return built


@pytest.mark.parametrize(
    ("recording", "vault", "length_getter", "entry_getter", "builder", "read"), CASES
)
@settings(derandomize=True, max_examples=25, deadline=None)
@given(length=st.one_of(st.integers(0, LIMIT), st.integers(LIMIT + 1, MAX_UINT256)))
@example(length=LIMIT)
@example(length=LIMIT + 1)
@example(length=MAX_UINT256)
def test_a_claimed_length_is_listed_up_to_the_limit_and_refused_past_it(
    recording: str,
    vault: ChecksumAddress,
    length_getter: str,
    entry_getter: str,
    builder: str,
    read: Read,
    length: int,
) -> None:
    case = (recording, vault, length_getter, entry_getter, builder, read, length)

    if length <= LIMIT:
        assert _entries_asked(*case) == length
        return
    with pytest.raises(ValueError, match="more than the 1000") as raised:
        _entries_asked(*case)

    message = str(raised.value)
    assert length_getter in message and str(length) in message
    # The CLI words a ValueError that mentions an "address" as a bad argument.
    assert "address" not in message.lower()


def _market_ids_asked(claimed: list[int]) -> list[tuple[ChecksumAddress, int]]:
    """The ``marketIds`` entries `_adapter_caps` asks of adapters claiming
    ``claimed`` markets each; failing on the first one past the limit."""
    adapters = [
        _Adapter(
            address=to_checksum_address(f"0x{i + 1:040x}"),
            real_assets=0,
            inner_vault=None,
            inner_is_v2=False,
            morpho=to_checksum_address("0x" + "99" * 20),
            lists_markets=True,
        )
        for i in range(len(claimed))
    ]
    counts = {a.address: n for a, n in zip(adapters, claimed, strict=True)}
    length = function_signature_to_4byte_selector("marketIdsLength()")
    asked: list[tuple[ChecksumAddress, int]] = []

    def answer(to: str, data: bytes) -> bytes:
        address = to_checksum_address(to)
        if data[:4] == length:
            return encode(["uint256"], [counts[address]])
        asked.append((address, int.from_bytes(data[4:], "big")))
        assert len(asked) <= LIMIT, "asked a market past the limit"
        raise ContractRevertError("execution reverted")

    ctx = Web3Context(rpc=MagicMock(), chain_id=ChainId(1), cache=NullCache())
    ctx.call = multicall_aware(answer)
    _adapter_caps(ctx, adapters)
    return asked


@settings(derandomize=True, max_examples=50, deadline=None)
@given(
    claimed=st.lists(
        st.one_of(st.integers(0, 40), st.integers(0, MAX_UINT256)), max_size=6
    )
)
@example(claimed=[LIMIT, 1])
@example(claimed=[LIMIT - 1, 0, 2, 5])
@example(claimed=[MAX_UINT256] * 3)
def test_the_markets_of_all_adapters_share_one_limit(claimed: list[int]) -> None:
    asked = _market_ids_asked(claimed)

    in_order = (
        (to_checksum_address(f"0x{a + 1:040x}"), i)
        for a, count in enumerate(claimed)
        for i in range(min(count, LIMIT))
    )
    assert asked == list(islice(in_order, LIMIT))
