"""The gateway: a program between an agent and paid web APIs.

The agent sends its request to the gateway instead of the seller. If the seller asks for money, the
gateway asks Tillkeeper, pays if the answer is yes, and passes the result back. The agent needs no
new code, only another address. This works for web requests and for MCP tools over HTTP.

A gateway spends the budget of one agent. Anyone who can reach it can spend that budget, so only the
agent should be able to reach it.
"""

import os
import tomllib
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from http.cookiejar import CookieJar, DefaultCookiePolicy
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from tillkeeper_client.client import CannotPay, PaymentHeld, PaymentStopped, Tillkeeper
from tillkeeper_client.paid_tools import explain, pay_if_asked, read_call

LARGEST_BODY = 10_000_000
METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]
NOT_PASSED_ON = {
    # These belong to one connection, not to the message.
    *("connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer"),
    *("transfer-encoding", "upgrade", "host", "content-length", "content-encoding"),
    "accept-encoding",
    # The gateway makes the payment. The agent does not.
    *("payment-signature", "x-payment"),
    # These are for us. The seller must not learn the task, or how much the agent expects to pay.
    *("tillkeeper-task", "tillkeeper-retry-key", "tillkeeper-quote"),
}


def _refuse(status: int, message: str, **more: Any) -> JSONResponse:
    return JSONResponse({"paid": False, "message": message, **more}, status_code=status)


def _stopped(error: PaymentStopped) -> JSONResponse:
    reply = _refuse(403, str(error), decision=dict(error.decision.data))
    if isinstance(error, PaymentHeld):
        reply.headers["Retry-After"] = "15"
    return reply


def _is_from_a_web_page(request: Request) -> bool:
    """Browsers add these. A web page must not be able to spend the agent's money."""
    return "origin" in request.headers or "sec-fetch-site" in request.headers


def _headers(headers: Iterable[tuple[bytes, bytes]]) -> list[tuple[bytes, bytes]]:
    """Keep the headers that belong to the message. One name can come more than once."""
    return [(k.lower(), v) for k, v in headers if k.lower().decode("latin-1") not in NOT_PASSED_ON]


def make_app(
    keeper: Tillkeeper,
    sellers: Mapping[str, str],
    hosts: frozenset[str] = frozenset({"127.0.0.1", "localhost"}),
    transport: httpx.AsyncBaseTransport | None = None,
) -> Starlette:
    """Build the gateway. `sellers` gives each allowed seller a short name."""
    paying = keeper.httpx(transport)
    # Cookies belong to the agent. The gateway passes them on, but keeps none.
    paying.cookies = CookieJar(DefaultCookiePolicy(allowed_domains=()))

    async def pass_on(request: Request) -> Response:
        # A name that is not ours means a web page has pointed its own name at this machine.
        if (request.url.hostname or "") not in hosts or _is_from_a_web_page(request):
            return _refuse(403, "This gateway does not accept requests from web pages.")
        base = sellers.get(request.path_params["seller"])
        if base is None:
            return _refuse(404, f"Unknown seller. Known: {', '.join(sorted(sellers))}.")
        path = request.scope["raw_path"].decode("ascii").split("/", 2)[2:]
        address = httpx.URL("/".join([base.rstrip("/"), *path]))
        if not address.path.startswith(httpx.URL(base).path) or ".." in address.path.split("/"):
            return _refuse(400, "This path is not allowed.")
        if query := request.scope["query_string"]:
            address = address.copy_with(query=query)
        if request.method == "GET" and "text/event-stream" in request.headers.get("accept", ""):
            # An MCP client may ask for an open stream of messages. MCP lets a server say no.
            return _refuse(405, "This gateway does not pass on open streams.")
        body = await request.body()
        if len(body) > LARGEST_BODY:
            return _refuse(413, "The request is too large.")
        task = request.headers.get("tillkeeper-task")
        retry_key = request.headers.get("tillkeeper-retry-key")
        quote = request.headers.get("tillkeeper-quote", "")
        if quote and not (quote.isascii() and quote.isdigit()):
            return _refuse(400, "Tillkeeper-Quote must be a whole number, in the smallest unit.")
        call = read_call(body) if request.method == "POST" else None

        async def send(content: bytes) -> httpx.Response:
            headers = _headers(request.headers.raw)
            return await paying.request(request.method, address, headers=headers, content=content)

        try:
            expected = int(quote) if quote else None
            with keeper.about(task=task, retry_key=retry_key, quoted_amount=expected):
                reply = await send(body)
                if call is not None:
                    reply = await pay_if_asked(keeper, str(address), call, reply, send)
        except CannotPay as error:
            if call is not None:
                return JSONResponse(explain(call, error))
            if isinstance(error, PaymentStopped):
                return _stopped(error)
            return _refuse(502, str(error), code=error.code)
        except httpx.HTTPError as error:
            return _refuse(502, f"The seller did not answer: {type(error).__name__}")
        answer = Response(reply.content, reply.status_code)
        answer.raw_headers += _headers(reply.headers.raw)
        return answer

    @asynccontextmanager
    async def run(_: Starlette) -> AsyncIterator[None]:
        yield
        await paying.aclose()
        await keeper.aclose()

    async def health(_: Request) -> Response:
        return JSONResponse({"status": "ok"})

    routes = [
        Route("/health", health),
        Route("/{seller}", pass_on, methods=METHODS),
        Route("/{seller}/{path:path}", pass_on, methods=METHODS),
    ]
    return Starlette(routes=routes, lifespan=run)


def from_environment(env: Mapping[str, str] = os.environ) -> Starlette:
    """Build the gateway from environment variables and a TOML file with the sellers."""
    needed = ["URL", "KEY", "SIGNER_URL", "GATEWAY_FILE"]
    if missing := [f"TILLKEEPER_{n}" for n in needed if not env.get(f"TILLKEEPER_{n}")]:
        raise SystemExit(f"Set these environment variables: {', '.join(missing)}")
    settings = tomllib.loads(Path(env["TILLKEEPER_GATEWAY_FILE"]).read_text(encoding="utf-8"))
    keeper = Tillkeeper(env["TILLKEEPER_URL"], env["TILLKEEPER_KEY"], env["TILLKEEPER_SIGNER_URL"])
    hosts = frozenset(settings.get("hosts", ["127.0.0.1", "localhost"]))
    return make_app(keeper, settings["sellers"], hosts)


def main() -> None:
    """Run the gateway on this machine only."""
    uvicorn.run(from_environment(), host="127.0.0.1", port=8402, access_log=False)


if __name__ == "__main__":
    main()
