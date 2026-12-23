"""The signer's small HTTP API: sign a payment, and tell the core service what was signed."""

import base64
import hmac
import json
import logging
import os
import traceback
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from tillkeeper_signer.signer import (
    DOMAINS,
    Domain,
    Payment,
    Refused,
    Signer,
    UsedTokens,
    load_account,
)

MAX_BODY = 16_384
log = logging.getLogger("uvicorn.error")
"""The web server's own log. It is set up already when the signer starts."""
ERRORS = {
    "internal_error": (500, "Something went wrong on our side.", "Do not pay. Try again later."),
    "invalid_request": (
        422,
        "The request is not in the right format.",
        "Fix it and try again.",
    ),
    "not_logged_in": (401, "The key is missing or not valid.", "Send a valid key."),
    "token_invalid": (403, "The approval token is not valid.", "Ask for a new check. Do not pay."),
    "token_expired": (403, "The approval token has expired.", "Ask for a new check. Do not pay."),
    "token_used": (
        409,
        "The approval token was already used.",
        "Ask for a new check for a new payment.",
    ),
    "token_mismatch": (
        403,
        "The payment is not the one that was approved.",
        "Ask for a check of the payment you want to make.",
    ),
    "wrong_owner": (
        403,
        "This wallet belongs to another owner.",
        "Use the signer of the owner that the agent works for.",
    ),
    "not_in_allowance": (
        403,
        "The allowance for when Tillkeeper is down does not cover this payment.",
        "Do not pay. Try again when Tillkeeper is back.",
    ),
    "allowance_used_up": (
        403,
        "The allowance for when Tillkeeper is down is used up.",
        "Do not pay. Try again when Tillkeeper is back.",
    ),
}


def _error(code: str) -> JSONResponse:
    status, message, next_step = ERRORS[code]
    body = {"code": code, "message": message, "next_step": next_step, "retry": False, "fields": []}
    return JSONResponse({"error": body}, status_code=status)


class Broken:
    """Answers in our format if something breaks. The log gets the place, never the text.

    The text of an error can repeat a value that somebody sent, such as a token.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass the request on, and catch what nobody else has caught."""
        try:
            await self._app(scope, receive, send)
        except Exception as error:
            if scope["type"] != "http":
                raise
            where = "".join(traceback.format_tb(error.__traceback__))
            log.error("unexpected error: %s\n%s", type(error).__name__, where)
            await _error("internal_error")(scope, receive, send)


async def _body(request: Request) -> bytes:
    """Read the body, and stop as soon as it is too large."""
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > MAX_BODY:
            raise Refused("invalid_request")
    return body


def _read(body: bytes) -> tuple[str, str, Payment]:
    """Read the request strictly: a token or an allowance, and the payment."""
    try:
        data: Any = json.loads(body)
        [kind] = data.keys() - {"payment"}
        text, payment = data[kind], Payment(**data["payment"])
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise Refused("invalid_request") from error
    texts = (text, payment.network, payment.asset, payment.payee, payment.amount)
    words = (payment.resource, payment.retry_key)
    if (
        kind not in ("token", "allowance")
        or not all(isinstance(t, str) for t in texts)
        or not all(isinstance(w, str | None) for w in words)
        or type(payment.max_timeout_seconds) is not int
    ):
        raise Refused("invalid_request")
    return kind, text, payment


def make_app(signer: Signer, core_secret: str) -> Starlette:
    """Build the API around a signer."""

    async def sign(request: Request) -> Response:
        try:
            kind, text, payment = _read(await _body(request))
            do = signer.sign if kind == "token" else signer.sign_from_allowance
            return JSONResponse(await run_in_threadpool(do, text, payment))
        except Refused as refused:
            return _error(refused.code)

    def from_core(request: Request) -> bool:
        sent = request.headers.get("authorization", "")
        return hmac.compare_digest(sent.encode(), f"Bearer {core_secret}".encode())

    async def tell(request: Request) -> Response:
        if not from_core(request):
            return _error("not_logged_in")
        recorded = request.path_params["recorded"]
        return JSONResponse(await run_in_threadpool(signer.tell, recorded))

    async def look_up(request: Request) -> Response:
        if not from_core(request):
            return _error("not_logged_in")
        owner, token_id = request.query_params.get("owner", ""), request.path_params["token_id"]
        try:
            return JSONResponse(await run_in_threadpool(signer.look_up, owner, token_id))
        except Refused as refused:
            return _error(refused.code)

    async def about(_: Request) -> Response:
        return JSONResponse({"status": "ok", "address": signer.address})

    return Starlette(
        middleware=[Middleware(Broken)],
        routes=[
            Route("/sign", sign, methods=["POST"]),
            Route("/tokens/{token_id}", look_up, methods=["POST"]),
            Route("/allowance-payments/{recorded:int}", tell, methods=["POST"]),
            Route("/health", about),
        ],
    )


def read_domains(path: str | None) -> Mapping[tuple[str, str], Domain]:
    """Read extra tokens for a local test chain."""
    if not path:
        return DOMAINS
    extra = json.loads(Path(path).read_text())
    return {
        **DOMAINS,
        **{(e["network"], e["asset"].lower()): Domain(e["name"], e["version"]) for e in extra},
    }


def read_owners(text: str) -> frozenset[str] | None:
    """Read the names of the owners of this wallet, with commas between them. "*" means all."""
    owners = frozenset(name.strip() for name in text.split(",")) - {""}
    if not owners or ("*" in owners and len(owners) > 1):
        raise SystemExit('SIGNER_OWNERS: write the names of the owners, or "*" for all of them')
    return None if owners == {"*"} else owners


def from_environment() -> Starlette:
    """Build the API from environment variables and key files."""
    env = os.environ
    needed = ["WALLET_KEY_FILE", "TOKEN_PUBLIC_KEY_FILE", "DATABASE_FILE", "CORE_SECRET", "OWNERS"]
    missing = [f"SIGNER_{name}" for name in needed if not env.get(f"SIGNER_{name}")]
    if missing:
        raise SystemExit(f"Set these environment variables: {', '.join(missing)}")
    public = base64.b64decode(Path(env["SIGNER_TOKEN_PUBLIC_KEY_FILE"]).read_text().strip())
    signer = Signer(
        load_account(Path(env["SIGNER_WALLET_KEY_FILE"]).read_text().strip()),
        Ed25519PublicKey.from_public_bytes(public),
        UsedTokens(env["SIGNER_DATABASE_FILE"]),
        owners=read_owners(env["SIGNER_OWNERS"]),
        domains=read_domains(env.get("SIGNER_EXTRA_TOKENS_FILE")),
    )
    return make_app(signer, env["SIGNER_CORE_SECRET"])
