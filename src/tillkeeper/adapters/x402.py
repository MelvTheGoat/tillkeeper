"""Read what an x402 seller asks for: the `PaymentRequired` message of x402 version 2.

The client libraries do this for you while they pay. This is for a program that has only the
message, for example to see what the answer would be.
"""

import base64
import binascii
import json
from collections.abc import Mapping
from typing import Any

from tillkeeper.adapters import CannotRead, Fields, text_of

VERSION = 2
LONGEST_NOTE = 4000


def read_header(value: str) -> dict[str, Any]:
    """Read the `PAYMENT-REQUIRED` header: JSON, written in Base64."""
    try:
        found = json.loads(base64.b64decode(value, validate=True))
    except (binascii.Error, ValueError) as error:
        raise CannotRead("this is not a PAYMENT-REQUIRED header") from error
    if not isinstance(found, dict):
        raise CannotRead("this is not a PAYMENT-REQUIRED header")
    return found


def read_required(message: Mapping[str, Any], number: int = 0) -> Fields:
    """Turn one offer of the seller into a payment. A seller can make several."""
    if message.get("x402Version") != VERSION:
        raise CannotRead(f"x402Version: must be {VERSION}")
    offers = message.get("accepts")
    if not isinstance(offers, list) or not 0 <= number < len(offers):
        raise CannotRead("accepts: there is no such offer")
    offer = offers[number]
    if not isinstance(offer, Mapping) or offer.get("scheme") != "exact":
        raise CannotRead('accepts: we can check only offers with the scheme "exact"')
    fields: Fields = {
        "payee": text_of(offer, "payTo"),
        "amount": text_of(offer, "amount"),
        "asset": text_of(offer, "asset"),
        "network": text_of(offer, "network"),
    }
    seller_says = message.get("resource")
    if isinstance(seller_says, Mapping):
        url, note = seller_says.get("url"), seller_says.get("description")
        if isinstance(url, str) and url:
            fields["resource"] = url
        if isinstance(note, str) and note:
            fields["note"] = note[:LONGEST_NOTE]
    return fields
