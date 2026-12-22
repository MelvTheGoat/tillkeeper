"""The payment request."""

from typing import Any

import pytest
from pydantic import ValidationError

from tillkeeper.contracts import ASSETS, PaymentRequest, find_asset


def test_it_reads_and_writes_the_same_thing(payment: dict[str, Any]) -> None:
    request = PaymentRequest.model_validate(payment)
    assert request.amount == 12500
    assert request.model_dump(mode="json", exclude_defaults=True) == {
        k: v for k, v in payment.items() if k != "version"
    }
    assert PaymentRequest.model_validate_json(request.model_dump_json()) == request


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("amount", "0"),
        ("amount", "-1"),
        ("amount", "0.01"),
        ("amount", 0.01),
        ("amount", 12500.0),
        ("amount", True),
        ("amount", "1e5"),
        ("amount", " 1"),
        ("amount", "\u0661\u0662"),
        ("amount", "9" * 32),
        ("payee", ""),
        ("payee", "not an address"),
        ("payee", "0x1234"),
        ("asset", "USD"),
        ("network", "base"),
        ("agent", "a b"),
        ("agent", "x" * 129),
        ("version", "2"),
        ("parent_agent", "research-bot"),
        ("expires_at", "2026-12-21T12:00:00"),
        ("payee_source", "my friend"),
        ("quoted_amount", "-1"),
        ("quoted_amount", "00"),
        ("quoted_amount", 0.0),
        ("quoted_amount", False),
        ("task", "x" * 4001),
        ("decimals", 18),
        ("approved", True),
    ],
)
def test_wrong_values_are_refused(payment: dict[str, Any], field: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        PaymentRequest.model_validate(payment | {field: value})


def test_an_agent_may_expect_something_to_be_free(payment: dict[str, Any]) -> None:
    for quote in ("0", 0):
        request = PaymentRequest.model_validate(payment | {"quoted_amount": quote})
        assert request.quoted_amount == 0
        assert '"quoted_amount":"0"' in request.model_dump_json()


def test_the_same_address_always_matches(payment: dict[str, Any]) -> None:
    shouting = payment | {"payee": "0x" + "AB" * 20, "asset": ASSETS[0].asset.upper()[2:]}
    shouting["asset"] = "0x" + shouting["asset"]
    assert PaymentRequest.model_validate(shouting) == PaymentRequest.model_validate(payment)


def test_a_bank_payment_keeps_its_letters(payment: dict[str, Any]) -> None:
    bank = payment | {"network": "bank", "asset": "EUR", "payee": "DE89370400440532013000"}
    assert PaymentRequest.model_validate(bank).payee == "DE89370400440532013000"


def test_amounts_use_our_own_table_of_decimals() -> None:
    usdc = ASSETS[0]
    assert usdc.show(12_500) == "0.0125 USDC"
    assert usdc.show(800_000) == "0.80 USDC"
    assert usdc.show(5_000_000) == "5.00 USDC"
    yen = find_asset("card", "JPY")
    assert yen is not None
    assert yen.show(500) == "500 JPY"
    assert find_asset("eip155:1", usdc.asset) is None
