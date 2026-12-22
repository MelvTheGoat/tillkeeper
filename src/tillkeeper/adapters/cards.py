"""Read card payments that wait for a yes: the webhook of Stripe Issuing.

A company gives an agent a virtual card. When a shop charges it, the card company sends a signed
message and waits 2 seconds for an answer. Other card companies have the same idea, but another
format. Each would need its own reader. Where the format is described: docs/sources.md.
"""

import hashlib
import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from tillkeeper.adapters import CannotRead, Fields, text_of

EVENT = "issuing_authorization.request"
OLDEST = timedelta(minutes=5)
"""An older message may be a copy that somebody sends again."""


class NotSigned(CannotRead):
    """The message does not come from the card company."""


@dataclass(frozen=True)
class CardPayment:
    """A shop wants to charge a card."""

    card: str
    real_money: bool
    fields: Fields | None
    """What would be paid. Empty if the shop only asks if the card is valid."""


def check_signature(body: bytes, header: str, secret: str, now: float) -> None:
    """Make sure that the card company wrote exactly this message, a short time ago."""
    parts = [part.partition("=") for part in header.split(",")]
    times = [value for name, _, value in parts if name.strip() == "t"]
    if len(times) != 1 or not (times[0].isascii() and times[0].isdigit() and len(times[0]) < 15):
        raise NotSigned("the signature has no time")
    expected = hmac.new(secret.encode(), f"{times[0]}.".encode() + body, hashlib.sha256)
    given = [value.strip().encode() for name, _, value in parts if name.strip() == "v1"]
    if not any(hmac.compare_digest(expected.hexdigest().encode(), one) for one in given):
        raise NotSigned("the signature is wrong")
    if abs(now - int(times[0])) > OLDEST.total_seconds():
        raise NotSigned("the message is too old")


def read_event(body: bytes) -> CardPayment | None:
    """Turn a message into a payment. Returns nothing if it does not ask for an answer."""
    try:
        event = json.loads(body)
    except ValueError as error:
        raise CannotRead("this is not valid JSON") from error
    if not isinstance(event, Mapping):
        raise CannotRead("this is not a message about a card")
    if event.get("type") != EVENT:
        return None
    data = event.get("data")
    asked = data.get("object") if isinstance(data, Mapping) else None
    if not isinstance(asked, Mapping):
        raise CannotRead("data.object: is missing")
    # Only the word false means test money. Anything else counts as real.
    real_money = asked.get("livemode") is not False or event.get("livemode") is not False
    return CardPayment(text_of(asked, "card", "id"), real_money, _fields(event, asked))


def _fields(event: Mapping[str, Any], asked: Mapping[str, Any]) -> Fields | None:
    wanted = asked.get("pending_request")
    amount = wanted.get("amount") if isinstance(wanted, Mapping) else None
    if type(amount) is not int or amount < 0:
        raise CannotRead("pending_request.amount: is not a whole number")
    if amount == 0:
        return None
    fields: Fields = {
        # A shop can ask for more money later, under the same number of the payment. Each message
        # has its own number, so each of them is checked.
        "retry_key": text_of(event, "id"),
        # The number that the card network gave the shop. A shop picks its own name.
        "payee": "".join(text_of(asked, "merchant_data", "network_id").split()),
        "amount": str(amount),
        "asset": text_of(asked, "pending_request", "currency").upper(),
        "network": "card",
    }
    shop = asked["merchant_data"].get("name")
    if isinstance(shop, str) and shop.strip():
        fields["payee_name"] = shop.strip()[:200]
    return fields
