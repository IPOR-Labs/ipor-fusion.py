"""Property: an API key in any part of a provider URL never survives redaction.

A provider URL carries its key in the userinfo, the path, the query or the
fragment, inside whatever text an exception wraps around it. Whatever the
URL's shape and its surroundings, the redacted text holds no part of the key,
and the MCP server's tool errors are redacted the same way.
"""

from __future__ import annotations

import asyncio
import string

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from mcp.server.fastmcp.exceptions import ToolError

from ipor_fusion.mcp.server import _RedactingFastMCP
from ipor_fusion.redaction import redact_provider_urls

# Keys are long tokens; no generated host, separator or surrounding text can
# contain one, since those never use uppercase letters.
_KEY = st.text(string.ascii_uppercase, min_size=12, max_size=40)
_LABEL = st.text(string.ascii_lowercase + string.digits, min_size=1, max_size=12)
_HOST = st.one_of(
    st.lists(_LABEL, min_size=1, max_size=4).map(".".join),
    st.sampled_from(["127.0.0.1", "[::1]", "localhost"]),
)
_PORT = st.one_of(st.just(""), st.integers(1, 65535).map(lambda port: f":{port}"))
_SAFE = string.ascii_lowercase + string.digits + "-._~!$&'()*+,;=:@%"
_SEGMENT = st.text(_SAFE, max_size=10)
_SURROUNDING = st.text(
    st.characters(
        blacklist_categories=("Cs",),
        blacklist_characters=string.ascii_uppercase,
    ),
    max_size=30,
)
_SEPARATOR = st.sampled_from([" ", "\n", "\t", " (", " '", ' "', " <", " url: ", ": "])
_PLACEMENTS = ("userinfo", "path", "query", "fragment")


@st.composite
def provider_urls(draw: st.DrawFn) -> tuple[str, str]:
    """A provider URL and the key it hides in one of its parts."""
    key = draw(_KEY)
    placement = draw(st.sampled_from(_PLACEMENTS))
    scheme = draw(st.sampled_from(["http", "https", "ws", "wss"]))
    userinfo = draw(st.sampled_from(["", f"{key}@", f"user:{key}@"]))
    if placement == "userinfo" and not userinfo:
        userinfo = f"{key}@"
    before, after = draw(_SEGMENT), draw(_SEGMENT)
    path = f"/{before}{key}{after}" if placement == "path" else f"/{before}"
    query = f"?apikey={key}{after}" if placement == "query" else ""
    fragment = f"#{key}" if placement == "fragment" else ""
    host, port = draw(_HOST), draw(_PORT)
    return f"{scheme}://{userinfo}{host}{port}{path}{query}{fragment}", key


@settings(max_examples=500)
@given(
    url=provider_urls(),
    prefix=_SURROUNDING,
    separator=_SEPARATOR,
    suffix=_SURROUNDING,
)
def test_no_key_survives_in_text(
    url: tuple[str, str], prefix: str, separator: str, suffix: str
):
    address, key = url
    redacted = redact_provider_urls(f"{prefix}{separator}{address} {suffix}")
    assert key not in redacted


@settings(max_examples=200)
@given(key=_KEY, segment=_SEGMENT, suffix=_SURROUNDING)
def test_no_key_survives_in_a_quoted_request_target(
    key: str, segment: str, suffix: str
):
    text = f"Max retries exceeded with url: /v2/{segment}{key}?a={key} {suffix}"
    assert key not in redact_provider_urls(text)


@settings(max_examples=50)
@given(url=provider_urls(), prefix=_SURROUNDING)
def test_no_key_survives_in_a_tool_error(url: tuple[str, str], prefix: str):
    address, key = url
    server = _RedactingFastMCP("redaction-property")

    @server.tool()
    def failing() -> str:
        raise RuntimeError(f"{prefix} for url: {address}")

    with pytest.raises(ToolError) as info:
        asyncio.run(server.call_tool("failing", {}))

    assert key not in str(info.value)
