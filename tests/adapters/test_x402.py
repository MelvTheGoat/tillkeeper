"""An x402 offer becomes a payment, and the seller's words stay claims."""

import base64
import json
from typing import Any

import pytest

from tillkeeper.adapters import CannotRead
from tillkeeper.adapters.x402 import read_header, read_required
from tillkeeper.contracts import PaymentRequest

OFFER = {
    "scheme": "exact",
    "network": "eip155:84532",
    "amount": "12500",
    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    "payTo": "0x" + "1" * 40,
    "maxTimeoutSeconds": 60,
}


def message(**changes: Any) -> dict[str, Any]:
    resource = {"url": "https://shop.test/weather", "description": "The weather today"}
    return {"x402Version": 2, "resource": resource, "accepts": [OFFER]} | changes


def test_an_offer_becomes_a_payment() -> None:
    header = base64.b64encode(json.dumps(message()).encode()).decode()
    fields = read_required(read_header(header))
    request = PaymentRequest(owner="acme", agent="buyer", retry_key="k", **fields)
    assert request.amount == 12500
    assert request.resource == "https://shop.test/weather"
    assert request.note == "The weather today"
    assert request.quoted_amount is None  # The seller's price is not what the agent expected.


@pytest.mark.parametrize(
    "changes",
    [
        {"x402Version": 1},
        {"accepts": []},
        {"accepts": "all"},
        {"accepts": [{**OFFER, "scheme": "upto"}]},
        {"accepts": [{**OFFER, "payTo": ""}]},
        {"accepts": [{**OFFER, "amount": 12500}]},
    ],
)
def test_other_messages_are_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(CannotRead):
        read_required(message(**changes))


@pytest.mark.parametrize("text", ["", "no", "bm8=", "W10="])
def test_other_headers_are_refused(text: str) -> None:
    with pytest.raises(CannotRead):
        read_header(text)
