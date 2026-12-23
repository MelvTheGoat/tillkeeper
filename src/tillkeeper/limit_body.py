"""Refuse a request that is too large or too slow, before it fills the memory."""

import asyncio

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from tillkeeper.contracts import ErrorCode, TillkeeperError

SECONDS = 20
"""How long a request may take to arrive. Else a caller could keep many of them open for ever."""


class LimitBody:
    """Reads the body of a request, up to a limit, and only then passes the request on."""

    def __init__(self, app: ASGIApp, largest: int) -> None:
        self._app, self._largest = app, largest

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass on a request that is small enough and arrives in time."""
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        try:
            async with asyncio.timeout(SECONDS):
                body = await self._read(receive)
        except TimeoutError:
            await _refuse(ErrorCode.TOO_SLOW, scope, receive, send)
            return
        except TillkeeperError as error:
            await _refuse(error.code, scope, receive, send)
            return
        if body is None:
            return
        whole: Message | None = {"type": "http.request", "body": body, "more_body": False}

        async def replay() -> Message:
            nonlocal whole
            if whole is None:
                return await receive()
            message, whole = whole, None
            return message

        await self._app(scope, replay, send)

    async def _read(self, receive: Receive) -> bytes | None:
        """Return the whole body, or nothing if the caller has gone."""
        parts, size = [], 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                return None
            parts.append(message.get("body", b""))
            size += len(parts[-1])
            if size > self._largest:
                raise TillkeeperError(ErrorCode.TOO_LARGE)
            if not message.get("more_body", False):
                return b"".join(parts)


async def _refuse(code: ErrorCode, scope: Scope, receive: Receive, send: Send) -> None:
    error = TillkeeperError(code)
    body = error.response().model_dump(mode="json")
    # The rest of the body is still on its way. Nobody will read it.
    reply = JSONResponse(body, error.status, {"Connection": "close"})
    await reply(scope, receive, send)
