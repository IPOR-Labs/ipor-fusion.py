"""Answers given to an HTTP client at its lowest layer.

`answering(reply)` replaces the socket under requests, so web3 and `RpcClient`
both run unpatched from their own API down to the HTTP adapter, on the same bytes.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from unittest.mock import create_autospec, patch

from requests import PreparedRequest, Response
from requests.adapters import HTTPAdapter

URL = "http://node.invalid"
Reply = Callable[[dict[str, object]], object]


@contextmanager
def answering(reply: Reply) -> Iterator[list[dict[str, object]]]:
    """Every request is answered with ``reply(request)``: bytes as they are,
    anything else as JSON. Yields the list of requests seen."""
    seen: list[dict[str, object]] = []

    def send(
        _adapter: HTTPAdapter, request: PreparedRequest, **_kwargs: object
    ) -> Response:
        assert isinstance(request.body, bytes)
        payload = json.loads(request.body)
        seen.append(payload)
        answer = reply(payload)
        response = Response()
        response.status_code = 200
        response.request = request
        response.url = URL
        response._content = (
            answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        )
        return response

    with patch.object(
        HTTPAdapter, "send", create_autospec(HTTPAdapter.send, side_effect=send)
    ):
        yield seen


def result(value: object) -> Reply:
    return lambda request: {"jsonrpc": "2.0", "id": request["id"], "result": value}


def error(value: object) -> Reply:
    return lambda request: {"jsonrpc": "2.0", "id": request["id"], "error": value}
