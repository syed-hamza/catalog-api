from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, cast

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import ClientDisconnect
from starlette.responses import PlainTextResponse

_BODY_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class RequestBodyLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, max_bytes: int) -> None:
        super().__init__(app)
        self._max_bytes = max_bytes

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except ValueError:
                return PlainTextResponse("invalid content-length", status_code=400)
            if declared_length > self._max_bytes:
                return PlainTextResponse("request body too large", status_code=413)

        if request.method not in _BODY_METHODS:
            return await call_next(request)

        received = 0
        too_large = False

        async def limited_receive() -> dict[str, Any]:
            nonlocal received, too_large
            message = await request.receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self._max_bytes:
                    too_large = True
                    return {"type": "http.disconnect"}
            return cast(dict[str, Any], message)

        limited_request = Request(request.scope, limited_receive)
        try:
            response = await call_next(limited_request)
        except ClientDisconnect:
            if too_large:
                return PlainTextResponse("request body too large", status_code=413)
            raise
        if too_large:
            return PlainTextResponse("request body too large", status_code=413)
        return response


class RequestTimeoutMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, timeout_seconds: float) -> None:
        super().__init__(app)
        self._timeout_seconds = timeout_seconds

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        try:
            return await asyncio.wait_for(call_next(request), timeout=self._timeout_seconds)
        except TimeoutError:
            return PlainTextResponse("request timeout", status_code=504)
