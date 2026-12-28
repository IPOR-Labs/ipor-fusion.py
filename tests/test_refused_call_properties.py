"""Property: an error answer to an ``eth_call`` reads as a contract revert only if
it says so (in its text, its code or by carrying revert data), whatever else its
``data`` holds; and an answer that does say so is never taken for a refusal."""

from __future__ import annotations

import pytest
from _wire import URL, answering, error
from eth_utils import to_checksum_address
from hypothesis import example, given
from hypothesis import strategies as st

from ipor_fusion import ChainId, RpcClient, Web3Context
from ipor_fusion.errors import ContractRevertError, RpcResponseError

ADDRESS = to_checksum_address("0x" + "11" * 20)


def _says_nothing(text: str) -> bool:
    return "revert" not in text.lower()


_TEXT = st.text(max_size=40).filter(_says_nothing)
# No "0x" string: with four bytes or more that is revert data.
_WORDS = _TEXT.filter(lambda text: not text.startswith("0x"))
_JUNK_DATA = st.one_of(
    st.none(),
    _WORDS,
    st.dictionaries(
        _TEXT, st.one_of(st.none(), st.integers(), st.booleans(), _WORDS), max_size=3
    ),
)
# 3 is the code kept for reverts.
_CODES = st.integers(-33_000, -1)
_SELECTORS = st.binary(min_size=4, max_size=4).filter(
    # Panic and OffchainLookup decode their arguments.
    lambda raw: raw.hex() not in ("4e487b71", "556f1830", "08c379a0")
)


def _call_answered(answer: dict[str, object]) -> None:
    """An ``eth_call`` the node answers with the error ``answer``."""
    with answering(error(answer)):
        ctx = Web3Context(RpcClient(URL), ChainId(1))
        ctx.call(ADDRESS, b"\x01\x02\x03\x04")


@given(_CODES, _TEXT.filter(bool), _JUNK_DATA)
@example(-32005, "rate limited", None)
@example(-32005, "rate limited", {})
@example(-32005, "rate limited", "ten characters or more")
def test_an_error_that_names_no_revert_is_a_refusal(
    code: int, message: str, data: object
) -> None:
    with pytest.raises(RpcResponseError) as info:
        _call_answered({"code": code, "message": message, "data": data})
    assert info.value.message == message


@given(_CODES, _TEXT.filter(bool), _SELECTORS, st.binary(max_size=64), st.booleans())
def test_revert_data_is_a_revert_whatever_the_message(
    code: int, message: str, selector: bytes, arguments: bytes, nested: bool
) -> None:
    data = "0x" + (selector + arguments).hex()
    with pytest.raises(ContractRevertError):
        _call_answered(
            {
                "code": code,
                "message": message,
                "data": {"data": data} if nested else data,
            }
        )


@given(_CODES, _TEXT, _TEXT, st.sampled_from([None, {}, {"data": "0x"}]))
def test_a_message_that_names_a_revert_is_one(
    code: int, before: str, after: str, data: object
) -> None:
    message = f"{before}execution reverted{after}"
    with pytest.raises(ContractRevertError):
        _call_answered({"code": code, "message": message, "data": data})
