"""Pay per check: an agent without an account pays for one check over x402, in test USDC.

Nobody has to sign up, so nobody has told us their limits, and there is no past to compare with.
The answer uses only the rules that need neither, and public facts about the payee. It is advice:
there is no approval token, and our signer pays nothing for strangers. Nothing is stored.

The payment is taken after the answer is ready and before it is shown. So nobody pays for an error,
and nobody sees an answer without paying. A payment works once, because the token contract lets a
signed payment go through only once.
"""

import base64
import binascii
import json
from datetime import datetime, timedelta
from typing import Any

import httpx
from pydantic import Field, ValidationError

from tillkeeper.contracts import (
    BASE_SEPOLIA,
    ErrorCode,
    PayeeView,
    PaymentRequest,
    Policy,
    Reason,
    TillkeeperError,
    Verdict,
    find_asset,
    not_in_format,
)
from tillkeeper.contracts.assets import BASE_SEPOLIA_USDC
from tillkeeper.contracts.types import Contract
from tillkeeper.service.config import Shop
from tillkeeper.service.db import Pool
from tillkeeper.service.payees import public_view
from tillkeeper.service.rules import NEED_NO_OWNER, Facts, apply_rules
from tillkeeper.service.sanctions import too_old

REQUIRED, SIGNATURE, RESPONSE = "PAYMENT-REQUIRED", "PAYMENT-SIGNATURE", "PAYMENT-RESPONSE"
"""The names of the x402 headers, version 2."""
STRANGER = "no-account"
USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
"""Our own code writes addresses in small letters, but a facilitator needs the checksum."""
SECONDS = 60
"""How long the signed payment must stay valid."""
LONGEST_HEADER = 16_384
FACILITATOR_SECONDS = 30.0
POLICY = Policy.model_validate(
    {
        "version": 1,
        "currency": "USD",
        # A policy must have a limit. No rule that we use here looks at it.
        "limits": {"windows": [{"hours": 24, "amount": "1"}]},
        "assets": [{"network": BASE_SEPOLIA, "asset": BASE_SEPOLIA_USDC}],
        "approval": {"times_quote": 1.5},
    }
)
"""What we use for everybody: a price that is more than 1.5 times the quote needs a second look."""


class PaidCheckBody(Contract):
    """The payment that a stranger wants to make. The fields are the same as for a normal check."""

    payee: str
    amount: str
    asset: str
    network: str
    resource: str | None = None
    expires_at: datetime | None = None
    quoted_amount: str | None = None
    payee_name: str | None = None
    note: str | None = None


class PaidCheck(Contract):
    """The answer. It is advice, not an approval."""

    decision: Verdict = Field(description="What the rules say that need no account.")
    reasons: tuple[Reason, ...]
    payee: PayeeView = Field(description="Public facts about the payee.")
    not_checked: tuple[str, ...] = (
        "limits and budgets",
        "what this agent usually does",
        "if the same payment was made before",
    )


def terms(shop: Shop) -> dict[str, Any]:
    """What the buyer must sign. The network is fixed: test money only."""
    return {
        "scheme": "exact",
        "network": BASE_SEPOLIA,
        "asset": USDC,
        "amount": str(int(shop.price * 1_000_000)),
        "payTo": shop.wallet,
        "maxTimeoutSeconds": SECONDS,
        "extra": {"name": "USDC", "version": "2"},
    }


class PaymentNeeded(TillkeeperError):
    """Nothing valid was paid. The header says how to pay."""

    def __init__(self, shop: Shop, url: str, why: str) -> None:
        super().__init__(ErrorCode.PAYMENT_NEEDED, *([why] if why else []))
        about = {"url": url, "description": "One risk check", "mimeType": "application/json"}
        message = {
            "x402Version": 2,
            "error": why or "Payment required",
            "resource": about,
            "accepts": [terms(shop)],
        }
        self.header = _pack(message)


def _pack(message: object) -> str:
    return base64.b64encode(json.dumps(message).encode()).decode()


def as_request(body: PaidCheckBody) -> PaymentRequest:
    """Check the fields as strictly as for a normal check, before anybody pays."""
    given = body.model_dump(exclude_none=True)
    try:
        request = PaymentRequest.model_validate(
            {"owner": STRANGER, "agent": STRANGER, "retry_key": STRANGER} | given
        )
    except ValidationError as error:
        raise not_in_format((e["loc"], e["msg"]) for e in error.errors()) from None
    if find_asset(request.network, request.asset) is None:
        raise TillkeeperError(ErrorCode.INVALID_REQUEST, "asset: we do not know this asset")
    return request


async def look(pool: Pool, request: PaymentRequest) -> PaidCheck:
    """Work out the answer."""
    now, payee, sanctioned = await public_view(pool, request.payee)
    facts = Facts(now, STRANGER, STRANGER, POLICY, payee_sanctioned=sanctioned)
    outcome = apply_rules(request, facts, NEED_NO_OWNER)
    return PaidCheck(decision=outcome.verdict, reasons=outcome.reasons, payee=payee)


def read_payment(shop: Shop, url: str, header: str) -> dict[str, Any]:
    """Read the signed payment. One that does not match our terms never leaves this machine."""
    try:
        if len(header) > LONGEST_HEADER:
            raise ValueError
        payment = json.loads(base64.b64decode(header, validate=True))
        accepted = payment["accepted"]
        fits = payment["x402Version"] == 2 and isinstance(payment["payload"], dict)
        same = all(
            str(accepted[name]).lower() == str(terms(shop)[name]).lower()
            for name in ("scheme", "network", "asset", "amount", "payTo")
        )
    except (binascii.Error, ValueError, KeyError, TypeError, RecursionError):
        raise PaymentNeeded(shop, url, "the payment cannot be read") from None
    if not fits or not same:
        raise PaymentNeeded(shop, url, "the payment does not fit our terms")
    found: dict[str, Any] = payment
    return found


async def _ask(
    http: httpx.AsyncClient, shop: Shop, what: str, payment: dict[str, Any]
) -> dict[str, Any]:
    """Send the payment to the facilitator. It checks it against our terms, not the buyer's."""
    body = {"x402Version": 2, "paymentPayload": payment, "paymentRequirements": terms(shop)}
    try:
        reply = await http.post(
            f"{shop.facilitator}/{what}", json=body, timeout=FACILITATOR_SECONDS
        )
        found = reply.raise_for_status().json()
    except (httpx.HTTPError, ValueError) as error:
        raise TillkeeperError(ErrorCode.UNAVAILABLE) from error
    if not isinstance(found, dict):
        raise TillkeeperError(ErrorCode.UNAVAILABLE)
    return found


async def sell_check(
    pool: Pool,
    http: httpx.AsyncClient,
    shop: Shop,
    url: str,
    request: PaymentRequest,
    header: str,
    sanctions_within: timedelta | None = None,
) -> tuple[PaidCheck, str]:
    """Check the payment for the check, work out the answer, take the money, then give both."""
    async with pool.acquire() as connection:
        if await too_old(connection, sanctions_within):
            raise TillkeeperError(ErrorCode.UNAVAILABLE)  # Our advice would be worth little.
    payment = read_payment(shop, url, header)
    checked = await _ask(http, shop, "verify", payment)
    if checked.get("isValid") is not True:
        raise PaymentNeeded(shop, url, "the payment is not valid")
    answer = await look(pool, request)
    settled = await _ask(http, shop, "settle", payment)
    if settled.get("success") is not True:
        raise PaymentNeeded(shop, url, "the payment did not go through")
    return answer, _pack(settled)
