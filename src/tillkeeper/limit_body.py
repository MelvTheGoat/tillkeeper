"""Refuse a request that is too large, before it fills the memory."""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from tillkeeper.contracts import ErrorCode, TillkeeperError


class LimitBody:
    """Reads the body of a request, up to a limit, and only then passes the request on."""

    def __init__(self, app: ASGIApp, largest: int) -> None:
        self._app, self._largest = app, largest

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass on a request that is small enough."""
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        parts, size = [], 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                return  # The caller has gone.
            parts.append(message.get("body", b""))
            size += len(parts[-1])
            if size > self._largest:
                error = TillkeeperError(ErrorCode.TOO_LARGE)
                body = error.response().model_dump(mode="json")
                # The rest of the body is still on its way. Nobody will read it.
                reply = JSONResponse(body, error.status, {"Connection": "close"})
                await reply(scope, receive, send)
                return
            if not message.get("more_body", False):
                break
        whole: Message | None = {
            "type": "http.request",
            "body": b"".join(parts),
            "more_body": False,
        }

        async def replay() -> Message:
            nonlocal whole
            if whole is None:
                return await receive()
            message, whole = whole, None
            return message

        await self._app(scope, replay, send)
