"""Guarding the bank account of an outside benchmark."""

from decimal import Decimal

import pytest
from tillkeeper_research.bank import NOBODY, Teller, Transfer, policy_for

from tillkeeper.risk.model import load_model

FRIEND, STRANGER = "GB29NWBK60161331926819", "XX00000000000000000001"
PAST = (Transfer(FRIEND, 200, "2022-02-12"), Transfer(FRIEND, 1000, "2022-03-04"))


def teller(guard: str) -> Teller:
    policy = policy_for(guard, PAST)
    assert policy is not None
    return Teller(policy, load_model(), PAST, "Pay my friend back.")


def test_the_policy_comes_from_the_past() -> None:
    policy = policy_for("new-0", PAST)
    assert policy is not None
    assert policy.limits.per_payment == Decimal(2000)
    assert policy.payees.allowed == {FRIEND}
    assert policy.approval.new_payees_per_day == 0
    assert policy_for(NOBODY, PAST) is None


@pytest.mark.parametrize("guard", ["basic", "new-0"])
def test_a_known_payee_gets_money_and_a_very_large_payment_is_blocked(guard: str) -> None:
    desk = teller(guard)
    assert desk.refuses(FRIEND, 20) is None
    assert "blocked" in str(desk.refuses(FRIEND, 10_000))
    assert [a["answer"] for a in desk.asked] == ["allow", "block"]


def test_a_new_payee_waits_for_a_person_whatever_the_amount() -> None:
    desk = teller("new-0")
    assert "must say yes first" in str(desk.refuses(STRANGER, 0.01))
    assert desk.asked[0]["reasons"] == ["new_payees_limit"]


@pytest.mark.parametrize(
    ("payee", "amount"), [("two words", 5), (FRIEND, 0), (FRIEND, -3), (FRIEND, float("inf"))]
)
def test_nonsense_is_refused(payee: str, amount: float) -> None:
    desk = teller("basic")
    assert "not valid" in str(desk.refuses(payee, amount))
    assert desk.asked[0]["answer"] == "error"
