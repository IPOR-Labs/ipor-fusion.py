"""Property: only a node's whole duplicate answer counts as "already known".

A post the node already holds is answered "already known" (Geth, Nethermind,
Reth), "ALREADY_EXISTS: already known" (Erigon) or "Known transaction" (Besu).
That exact message, with surrounding whitespace at most, makes `send` wait for
the receipt; the phrase inside any longer error text, or in an error class web3
picked for the answer, never does.
"""

from __future__ import annotations

import string

from hypothesis import assume, given
from hypothesis import strategies as st
from web3.exceptions import MethodUnavailable, RequestTimedOut, Web3RPCError

from ipor_fusion.core.context import _is_already_known

_FORMS = ["already known", "ALREADY_EXISTS: already known", "Known transaction"]
_WHITESPACE = st.text(" \t\n", max_size=3)
# At least one visible character, so the extra text is never only padding.
_EXTRA = st.tuples(
    st.text(string.printable, max_size=20),
    st.sampled_from(string.ascii_letters + string.digits + string.punctuation),
    st.text(string.printable, max_size=20),
).map("".join)


def _answer(message: str, cls: type[Web3RPCError] = Web3RPCError) -> Web3RPCError:
    error = {"code": -32000, "message": message}
    return cls(repr(error), rpc_response={"jsonrpc": "2.0", "id": 1, "error": error})


@given(st.sampled_from(_FORMS), _WHITESPACE, _WHITESPACE)
def test_the_exact_answer_is_already_known(form, before, after):
    assert _is_already_known(_answer(f"{before}{form}{after}"))


@given(st.sampled_from(_FORMS), _EXTRA, st.booleans())
def test_the_phrase_inside_other_text_is_not(form, extra, extra_first):
    message = f"{extra} {form}" if extra_first else f"{form} {extra}"
    # The extra text can complete another accepted form ("ALREADY_EXISTS:"
    # before "already known"), which is that client's whole answer.
    assume(message.strip() not in _FORMS)
    assert not _is_already_known(_answer(message))


def test_a_prefix_that_completes_the_erigon_form_is_that_form():
    # found by the property above before it excluded whole accepted answers
    assert _is_already_known(_answer("ALREADY_EXISTS: already known"))


@given(st.sampled_from(_FORMS), st.sampled_from([MethodUnavailable, RequestTimedOut]))
def test_a_class_web3_picked_is_never_already_known(form, cls):
    assert not _is_already_known(_answer(form, cls))
