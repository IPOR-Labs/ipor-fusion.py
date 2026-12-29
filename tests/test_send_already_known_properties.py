"""Property: only a node's whole duplicate answer counts as "already known".

A post the node already holds is answered "already known" (Geth, Nethermind,
Reth), "ALREADY_EXISTS: already known" (Erigon) or "Known transaction" (Besu).
That exact message, with surrounding whitespace at most, makes `send` wait for
the receipt; the phrase inside any longer error text, or in the answer of a node
without the method, never does.
"""

from __future__ import annotations

import string
from collections.abc import Sequence

from _wire import URL
from hypothesis import assume, given
from hypothesis import strategies as st

from ipor_fusion import ChainId, Web3Context, parse_tx_hash
from ipor_fusion.core import rpc_codec
from ipor_fusion.core.rpc import RpcClient
from ipor_fusion.errors import RpcResponseError
from ipor_fusion.types import Nonce

_FORMS = ["already known", "ALREADY_EXISTS: already known", "Known transaction"]
_WHITESPACE = st.text(" \t\n", max_size=3)
# At least one visible character, so the extra text is never only padding.
_EXTRA = st.tuples(
    st.text(string.printable, max_size=20),
    st.sampled_from(string.ascii_letters + string.digits + string.punctuation),
    st.text(string.printable, max_size=20),
).map("".join)


class _RefusingNode(RpcClient):
    def __init__(self, message: str, code: int) -> None:
        super().__init__(URL)
        self._error = {"code": code, "message": message}

    def request(self, method: str, params: Sequence[object]) -> object:
        response = {"jsonrpc": "2.0", "id": 1, "error": self._error}
        return rpc_codec.unwrap(response, 1, executes=False)


def _counts_as_posted(message: str, code: int = -32000) -> bool:
    ctx = Web3Context(_RefusingNode(message, code), ChainId(1))
    try:
        ctx._post_raw_transaction(b"\xf8", parse_tx_hash("0x" + "ee" * 32), Nonce(0))
    except RpcResponseError:
        return False
    return True


@given(st.sampled_from(_FORMS), _WHITESPACE, _WHITESPACE)
def test_the_exact_answer_is_already_known(form, before, after):
    assert _counts_as_posted(f"{before}{form}{after}")


@given(st.sampled_from(_FORMS), _EXTRA, st.booleans())
def test_the_phrase_inside_other_text_is_not(form, extra, extra_first):
    message = f"{extra} {form}" if extra_first else f"{form} {extra}"
    # The extra text can complete another accepted form ("ALREADY_EXISTS:"
    # before "already known"), which is that client's whole answer.
    assume(message.strip() not in _FORMS)
    assert not _counts_as_posted(message)


def test_a_prefix_that_completes_the_erigon_form_is_that_form():
    # found by the property above before it excluded whole accepted answers
    assert _counts_as_posted("ALREADY_EXISTS: already known")


@given(st.sampled_from(_FORMS))
def test_a_missing_method_is_never_already_known(form):
    assert not _counts_as_posted(form, code=-32601)
