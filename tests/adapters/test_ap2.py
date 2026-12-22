"""A mandate counts only if somebody the owner trusts signed it, and only for this payment."""

import base64
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from tests.adapters.mandates import (
    NOW,
    SHOP,
    Signer,
    b64,
    chain,
    closed,
    digest,
    direct,
    follow,
    opened,
    shown,
)
from tillkeeper.adapters.ap2 import (
    DoesNotFit,
    Mandate,
    NotValid,
    Used,
    check_mandate,
    used_up,
)
from tillkeeper.contracts import PaymentRequest

PERSON, AGENT = Signer(), Signer("agent-1")
AT = datetime.fromtimestamp(NOW, UTC)
TODAY = AT.date()
RANGE = {"type": "payment.amount_range", "currency": "USD", "min": 0, "max": 2000}
P256 = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
"""The order of the curve: how many different signature numbers there are."""


def pay(**changes: Any) -> PaymentRequest:
    fields = {
        "owner": "acme",
        "agent": "buyer",
        "retry_key": "k1",
        "payee": "shop-1",
        "amount": "500",
        "asset": "USD",
        "network": "card",
    }
    return PaymentRequest.model_validate(fields | changes)


def check(text: str, *keys: Signer, **changes: Any) -> Mandate:
    trusted = [key.trusted for key in keys or (PERSON,)]
    return check_mandate(text, trusted, pay(**changes), AT)


def test_a_person_can_sign_one_payment() -> None:
    mandate = check(direct(PERSON, closed()))
    assert mandate.amount == Decimal("5.00")
    assert len(mandate.fingerprints) == 1
    assert mandate.budgets == ()


def test_an_agent_can_sign_a_payment_inside_the_limits_of_a_person() -> None:
    mandate = check(chain(PERSON, AGENT, RANGE))
    assert len(mandate.fingerprints) == 2


def test_an_agent_can_pass_a_part_of_its_room_to_another_agent() -> None:
    helper = Signer("helper-1")
    first = direct(PERSON, opened(AGENT, RANGE))
    smaller = {**RANGE, "max": 600}
    text = follow(follow(first, AGENT, opened(helper, smaller)), helper, closed())
    assert len(check(text).fingerprints) == 3
    too_much = closed(payment_amount={"amount": 700, "currency": "USD"})
    text = follow(follow(first, AGENT, opened(helper, smaller)), helper, too_much)
    with pytest.raises(DoesNotFit, match="amount_range"):
        check(text, amount="700")


def test_tokens_and_bank_money_compare_by_worth() -> None:
    usdc = {
        "network": "eip155:84532",
        "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        "payee": "0x" + "Ab" * 20,
    }
    text = direct(PERSON, closed(payee={"id": "0x" + "aB" * 20, "name": "A shop"}))
    assert check(text, amount="5000000", **usdc)
    with pytest.raises(DoesNotFit):
        check(text, amount="5000001", **usdc)


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": "501"},
        {"amount": "499"},
        {"asset": "EUR"},
        {"payee": "shop-2"},
        {"payee": "Shop-1"},
    ],
)
def test_another_payment_does_not_fit(changes: dict[str, Any]) -> None:
    with pytest.raises(DoesNotFit):
        check(direct(PERSON, closed()), **changes)


@pytest.mark.parametrize(
    "amount", [5.0, "500", True, 0, -500, None, {"amount": 500}], ids=lambda v: repr(v)
)
def test_a_strange_amount_does_not_fit(amount: Any) -> None:
    text = direct(PERSON, closed(payment_amount={"amount": amount, "currency": "USD"}))
    with pytest.raises(DoesNotFit):
        check(text)


# Who signed it.


def test_only_a_trusted_key_counts() -> None:
    stranger = Signer()
    with pytest.raises(NotValid):
        check(direct(stranger, closed()))
    with pytest.raises(NotValid):
        check_mandate(direct(PERSON, closed()), [], pay(), AT)
    assert check(direct(stranger, closed()), stranger)


def test_a_mandate_without_the_name_of_a_key_is_tried_with_each() -> None:
    text = PERSON.sign(closed(), kid=None) + "~"
    assert check(text, Signer("other"), PERSON)
    with pytest.raises(NotValid):
        check(text, Signer("other"))


def test_the_agent_must_use_the_key_that_the_person_named() -> None:
    thief = Signer("agent-1")
    with pytest.raises(NotValid, match="signature"):
        check(follow(direct(PERSON, opened(AGENT, RANGE)), thief, closed()))


def test_an_agent_cannot_write_its_own_first_part() -> None:
    with pytest.raises(NotValid):
        check(chain(AGENT, AGENT, RANGE))


@pytest.mark.parametrize("alg", ["none", "HS256", "ES384", None])
def test_other_ways_to_sign_are_refused(alg: str | None) -> None:
    with pytest.raises(NotValid, match="ES256"):
        check(PERSON.sign(closed(), alg=alg) + "~")


def test_a_header_that_must_be_understood_is_refused() -> None:
    with pytest.raises(NotValid, match="header"):
        check(PERSON.sign(closed(), crit=["exp"]) + "~")


def test_a_changed_claim_breaks_the_signature() -> None:
    head, payload, signature = PERSON.sign(closed()).split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
    claims["payment_amount"]["amount"] = 50000
    changed = b64(json.dumps(claims).encode())
    with pytest.raises(NotValid, match="signature"):
        check(f"{head}.{changed}.{signature}~", amount="50000")


def test_a_rewritten_signature_is_still_the_same_mandate() -> None:
    """Anyone can turn a signature (r, s) into (r, -s). It must not count as a new mandate."""
    text = direct(PERSON, closed())
    signed, _, signature = text[:-1].rpartition(".")
    raw = base64.urlsafe_b64decode(signature + "==")
    other = raw[:32] + (P256 - int.from_bytes(raw[32:])).to_bytes(32)
    copy = f"{signed}.{b64(other)}~"
    assert copy != text
    assert check(copy).fingerprints == check(text).fingerprints


# How the parts belong together.


def test_the_last_part_belongs_to_exactly_this_first_part() -> None:
    wide, narrow = (
        direct(PERSON, opened(AGENT, {**RANGE, "max": most})) for most in (100_000, 100)
    )
    signed_for_narrow = follow(narrow, AGENT, closed()).partition("~~")[2]
    with pytest.raises(NotValid, match="belong together"):
        check(f"{wide}~{signed_for_narrow}")
    with pytest.raises(NotValid, match="belong together"):
        check(follow(wide, AGENT, closed(), sd_hash=None))
    first = wide.partition("~")[0]
    assert check(follow(wide, AGENT, closed(), sd_hash=None, issuer_jwt_hash=digest(first)))


def test_an_open_mandate_alone_pays_nothing() -> None:
    with pytest.raises(NotValid, match="order"):
        check(direct(PERSON, opened(AGENT, RANGE)))


def test_a_closed_mandate_cannot_be_followed_by_another() -> None:
    first = direct(PERSON, closed(cnf={"jwk": AGENT.jwk}))
    with pytest.raises(NotValid, match="order"):
        check(follow(first, AGENT, closed()))


def test_a_chain_has_a_longest_length() -> None:
    text = direct(PERSON, opened(AGENT))
    for _ in range(5):
        text = follow(text, AGENT, opened(AGENT))
    with pytest.raises(NotValid, match="too many"):
        check(follow(text, AGENT, closed()))


def test_exactly_one_payment_is_shown() -> None:
    first = direct(PERSON, opened(AGENT, RANGE))
    one, two = shown(closed()), shown(closed(payee={"id": "shop-2", "name": "Other"}))
    hashes = [{"...": one[0]}, {"...": two[0]}]
    hidden = follow(first, AGENT, closed(), delegate_payload=hashes).rpartition("~~")
    signed = hidden[2].partition("~")[0]
    assert check(f"{first}~{signed}~{one[1]}~")
    for texts in ([], [one[1], two[1]]):
        with pytest.raises(NotValid, match="exactly one"):
            check("~".join([first, signed, *texts, ""]))


# Claims behind a hash.


def test_a_hidden_limit_is_refused() -> None:
    """The agent holds the mandate, so it could leave out what it does not like."""
    fingerprint, text = shown([{**RANGE, "max": 100}], "constraints")
    claims = opened(AGENT, constraints=None, _sd=[fingerprint])
    signed = PERSON.sign(claims)
    with pytest.raises(DoesNotFit, match="amount_range"):
        check(follow(f"{signed}~{text}~", AGENT, closed()))
    with pytest.raises(NotValid, match="hides"):
        check(follow(f"{signed}~", AGENT, closed()))


def test_a_hidden_entry_in_the_list_of_limits_is_refused() -> None:
    fingerprint, _ = shown({**RANGE, "max": 100})
    signed = direct(PERSON, opened(AGENT, constraints=[RANGE, {"...": fingerprint}]))
    with pytest.raises(NotValid, match="hides"):
        check(follow(signed, AGENT, closed()))


def test_a_list_of_payees_can_hide_the_ones_that_do_not_matter() -> None:
    mine, other = shown(SHOP), shown({"id": "shop-2", "name": "Other"})
    limit = {"type": "payment.allowed_payees", "allowed": [{"...": mine[0]}, {"...": other[0]}]}
    signed = PERSON.sign(opened(AGENT, limit))
    assert check(follow(f"{signed}~{mine[1]}~", AGENT, closed()))
    with pytest.raises(DoesNotFit, match="allowed_payees"):
        check(follow(f"{signed}~{other[1]}~", AGENT, closed()))


def test_a_claim_that_nobody_signed_is_refused() -> None:
    _, text = shown({"amount": 500, "currency": "USD"}, "payment_amount")
    signed = PERSON.sign(closed(payment_amount=None))
    with pytest.raises(NotValid, match="nobody signed"):
        check(f"{signed}~{text}~")


def test_a_claim_cannot_come_twice() -> None:
    fingerprint, text = shown({"amount": 500, "currency": "USD"}, "payment_amount")
    dear = {"amount": 9, "currency": "USD"}
    signed = PERSON.sign(closed(payment_amount=dear, _sd=[fingerprint]))
    with pytest.raises(NotValid, match="twice"):
        check(f"{signed}~{text}~")
    with pytest.raises(NotValid, match="twice"):
        check(f"{PERSON.sign(closed(_sd=[fingerprint]))}~{text}~{text}~")
    head, _, _ = PERSON.sign({}).split(".")
    doubled = b64(b'{"vct":"mandate.payment.1","vct":"mandate.payment.1"}')
    with pytest.raises(NotValid):
        check(f"{head}.{doubled}.{b64(bytes(64))}~")


# Time.


@pytest.mark.parametrize(
    "changes", [{"exp": NOW}, {"exp": NOW - 1}, {"iat": NOW + 61}, {"nbf": NOW + 61}, {"exp": "x"}]
)
def test_a_mandate_has_its_time(changes: dict[str, Any]) -> None:
    with pytest.raises(NotValid):
        check(direct(PERSON, closed(**changes)))
    with pytest.raises(NotValid):
        check(follow(direct(PERSON, opened(AGENT, **changes)), AGENT, closed()))


def test_clocks_may_differ_a_little() -> None:
    assert check(direct(PERSON, closed(iat=NOW + 59, nbf=NOW + 59)))


# Limits of the open mandate.


@pytest.mark.parametrize(
    ("limit", "changes"),
    [
        ({**RANGE, "max": 499}, {}),
        ({**RANGE, "min": 501}, {}),
        ({**RANGE, "currency": "EUR"}, {}),
        ({**RANGE, "max": 100.5}, {}),
        ({"type": "payment.amount_range", "currency": "USD"}, {}),
        ({"type": "payment.allowed_payees", "allowed": [{**SHOP, "name": "Other"}]}, {}),
        ({"type": "payment.allowed_payees"}, {}),
        ({"type": "payment.allowed_payment_instruments", "allowed": [{"id": "card-2"}]}, {}),
        ({"type": "payment.allowed_pisps", "allowed": [{"legal_name": "X"}]}, {}),
        ({"type": "payment.execution_date", "not_before": "2126-12-23"}, {}),
        ({"type": "payment.execution_date", "not_after": "2026-01-01"}, {}),
        (
            {"type": "payment.execution_date", "not_after": "2026-12-31"},
            {"execution_date": "2027-01-01"},
        ),
        ({"type": "payment.execution_date", "not_after": 7}, {}),
        ({"type": "payment.agent_recurrence", "frequency": "HOURLY"}, {}),
        ({"type": "payment.budget", "currency": "USD", "max": 1000.0}, {}),
        ({"type": "payment.budget", "currency": "EUR", "max": 1000}, {}),
        ({"type": "payment.something_new"}, {}),
        ({}, {}),
    ],
)
def test_a_limit_that_is_not_kept(limit: dict[str, Any], changes: dict[str, Any]) -> None:
    with pytest.raises(DoesNotFit):
        check(chain(PERSON, AGENT, limit, **changes))


@pytest.mark.parametrize(
    "limit",
    [
        {**RANGE, "min": 500, "max": 500},
        {"type": "payment.allowed_payees", "allowed": [SHOP]},
        {
            "type": "payment.allowed_payment_instruments",
            "allowed": [{"id": "card-1", "type": "card"}],
        },
        {"type": "payment.execution_date", "not_before": "2020-01-01", "not_after": "2126-01-01"},
        {"type": "payment.reference", "conditional_transaction_id": "abc"},
    ],
)
def test_a_limit_that_is_kept(limit: dict[str, Any]) -> None:
    assert check(chain(PERSON, AGENT, limit)).budgets == ()


def test_what_the_person_already_fixed_must_stay() -> None:
    signed = direct(PERSON, opened(AGENT, payee={"id": "shop-2", "name": "Other"}))
    with pytest.raises(DoesNotFit, match="payee"):
        check(follow(signed, AGENT, closed()))
    signed = direct(PERSON, opened(AGENT, payee=SHOP, transaction_id="only this one"))
    with pytest.raises(DoesNotFit, match="transaction_id"):
        check(follow(signed, AGENT, closed()))


# What was paid before.


def test_a_closed_mandate_is_good_for_one_payment() -> None:
    mandate = check(direct(PERSON, closed()))
    assert not used_up(mandate, {}, TODAY)
    used = {mandate.fingerprints[0]: Used(Decimal(5), 1, TODAY)}
    assert used_up(mandate, used, TODAY)


def test_an_open_mandate_has_its_own_budget() -> None:
    limit = {"type": "payment.budget", "currency": "USD", "max": 1200}
    mandate = check(chain(PERSON, AGENT, limit))
    of = mandate.fingerprints[0]
    assert not used_up(mandate, {of: Used(Decimal("7.00"), 1, TODAY)}, TODAY)
    assert used_up(mandate, {of: Used(Decimal("7.01"), 1, TODAY)}, TODAY)


@pytest.mark.parametrize(
    ("limit", "used", "over"),
    [
        ({"frequency": "ON_DEMAND", "max_occurrences": 2}, Used(times=1, last=TODAY), False),
        ({"frequency": "ON_DEMAND", "max_occurrences": 2}, Used(times=2, last=TODAY), True),
        ({"frequency": "DAILY"}, Used(times=1, last=TODAY), True),
        ({"frequency": "DAILY"}, Used(times=9, last=date(2020, 1, 1)), False),
        (
            {"frequency": "MONTHLY"},
            Used(times=1, last=date.fromordinal(TODAY.toordinal() - 27)),
            True,
        ),
        (
            {"frequency": "MONTHLY"},
            Used(times=1, last=date.fromordinal(TODAY.toordinal() - 28)),
            False,
        ),
    ],
)
def test_an_open_mandate_can_say_how_often(limit: dict[str, Any], used: Used, over: bool) -> None:
    mandate = check(chain(PERSON, AGENT, {"type": "payment.agent_recurrence", **limit}))
    assert used_up(mandate, {mandate.fingerprints[0]: used}, TODAY) is over


# Nonsense.


@pytest.mark.parametrize(
    "text",
    ["", "~", "~~", "a", "a~", "a.b.c~", "é~", "~~~~", "[]", "e30.e30.e30~", "x" * 60_000 + "~"],
)
def test_nonsense_is_not_valid(text: str) -> None:
    with pytest.raises(NotValid):
        check(text)


def test_a_proof_of_who_shows_it_is_not_supported() -> None:
    with pytest.raises(NotValid, match="end with"):
        check(direct(PERSON, closed()) + AGENT.sign({"nonce": "n"}, typ="kb+jwt"))


def test_deep_nesting_does_not_crash() -> None:
    deep = b64(b"[" * 40_000)
    with pytest.raises(NotValid):
        check(f"{deep}.{deep}.{b64(bytes(64))}~")
