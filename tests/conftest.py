"""Shared examples."""

from typing import Any

import pytest

from tillkeeper.contracts import PaymentRequest


@pytest.fixture
def payment() -> dict[str, Any]:
    """Return a complete, valid payment request as plain data."""
    return {
        "version": "1",
        "owner": "acme",
        "agent": "research-bot",
        "retry_key": "order-1",
        "payee": "0x" + "ab" * 20,
        "resource": "https://seller.example/report",
        "amount": "12500",
        "asset": "0x036cbd53842c5426634e7929541ec2318f3dcf7e",
        "network": "eip155:84532",
    }


@pytest.fixture
def request_(payment: dict[str, Any]) -> PaymentRequest:
    """Return the same payment request, already read."""
    return PaymentRequest.model_validate(payment)
