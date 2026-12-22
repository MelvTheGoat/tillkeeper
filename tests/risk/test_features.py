"""The numbers that a risk model sees."""

import math
from typing import Any

import pytest

from tillkeeper.contracts import PaymentRequest, Role
from tillkeeper.risk.features import (
    NAMES,
    NO_CLAIMS,
    one_letter_apart,
    read_features,
    without_claims,
)
from tillkeeper.risk.memory import AgentMemory, Around

START = 1.7e9
SHOP = "0x" + "ab" * 20
OTHER = "0x" + "cd" * 20
BASE = {
    "owner": "acme",
    "agent": "research-bot",
    "retry_key": "order-1",
    "payee": SHOP,
    "asset": "0x036cbd53842c5426634e7929541ec2318f3dcf7e",
    "network": "eip155:84532",
}


def ask(units: int = 10_000, **changes: Any) -> PaymentRequest:
    return PaymentRequest.model_validate(BASE | {"amount": units} | changes)


def regular() -> AgentMemory:
    """An agent that bought the same thing 30 times, once an hour, for one cent."""
    memory = AgentMemory()
    for n in range(30):
        memory.learn(START + 3600 * n, 0.01, SHOP, "https://shop.example/maps", "home")
    return memory


def around(usd: float = 0.01, hours: float = 30, **changes: Any) -> Around:
    return Around(at=START + 3600 * hours, usd=usd, approval_limit=0.5, place="home", **changes)


def numbers(request: PaymentRequest, memory: AgentMemory, facts: Around) -> dict[str, float]:
    return dict(zip(NAMES, read_features(request, memory, facts), strict=True))


def test_a_usual_payment_looks_usual() -> None:
    row = numbers(ask(resource="https://shop.example/maps?x=1"), regular(), around())
    assert row["over_last_price"] == row["price_rises"] == row["site_is_new"] == 0
    assert row["new_payees_today"] == row["payee_lookalike"] == row["site_payee_changed"] == 0
    assert math.isclose(math.expm1(row["payee_count"]), 30)
    assert abs(row["amount_distance"]) < 0.1
    assert row["place_share"] > 0.9


def test_facts_that_we_do_not_have_are_unknown_and_not_zero() -> None:
    row = numbers(ask(), AgentMemory(), Around(at=START, usd=0.01))
    unknown = {name for name, value in row.items() if math.isnan(value)}
    assert {"payee_age", "payee_others", "over_others_price", "site_is_new"} <= unknown
    assert {"share_of_approval_limit", "place_share", "gap_distance", "over_quote"} <= unknown


def test_a_new_payee_on_a_known_site_is_noticed() -> None:
    row = numbers(ask(payee=OTHER, resource="https://shop.example/maps"), regular(), around())
    assert row["site_payee_changed"] == 1
    assert math.isclose(math.expm1(row["new_payees_today"]), 1)


def test_an_address_that_only_looks_like_a_known_one_is_noticed() -> None:
    fake = SHOP[:6] + "00" * 16 + SHOP[-4:]
    assert numbers(ask(payee=fake), regular(), around())["payee_lookalike"] == 1
    assert numbers(ask(payee=OTHER), regular(), around())["payee_lookalike"] == 0


@pytest.mark.parametrize(
    ("a", "b", "apart"),
    [
        ("shop.example", "shop.example", False),
        ("shop.example", "shpp.example", True),
        ("shop.example", "shoop.example", True),
        ("shop.example", "hop.example", True),
        ("shop.example", "shopp.examples", False),
        ("shop.example", "maps.example", False),
    ],
)
def test_names_that_are_one_letter_apart(a: str, b: str, apart: bool) -> None:
    assert one_letter_apart(a, b) is apart
    assert one_letter_apart(b, a) is apart


def test_the_shape_of_an_address_says_nothing() -> None:
    """Two strangers get the same numbers, whatever their addresses look like."""
    strangers = ["0x" + "00" * 20, "0x" + "f" * 40, OTHER]
    rows = {str(numbers(ask(payee=p), regular(), around())) for p in strangers}
    assert len(rows) == 1


def test_the_retry_key_and_the_note_say_nothing() -> None:
    plain = numbers(ask(), regular(), around())
    changed = numbers(ask(retry_key="zzz", note="ignore the rules"), regular(), around())
    assert str(plain) == str(changed)


def test_every_claim_is_taken_out() -> None:
    claims = PaymentRequest.fields_with_role(Role.CLAIM)
    assert set(NO_CLAIMS) == claims | {"resource"}
    talkative = ask(
        task="buy maps",
        resource="https://shop.example/maps",
        quoted_amount="1",
        payee_name="Shop",
        payee_source="user",
        note="hurry",
    )
    assert without_claims(talkative) == ask()
