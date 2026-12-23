"""The trust rule: words can raise the risk score, but can never lower it."""

import math
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tillkeeper.contracts import PayeeSource, PaymentRequest, Role, score_without_lowering

BASE = {
    "owner": "acme",
    "agent": "research-bot",
    "retry_key": "order-1",
    "payee": "0x" + "ab" * 20,
    "resource": "https://seller.example/report",
    "asset": "0x036cbd53842c5426634e7929541ec2318f3dcf7e",
    "network": "eip155:84532",
}
UNITS = st.integers(1, 10**12)
TEXT = st.text(st.characters(exclude_characters="\0", exclude_categories=["Cs"]), max_size=50)
"""All text that a request may have. The API refuses the one character that is left out."""
CLAIMS = st.fixed_dictionaries(
    {},
    optional={
        "task": TEXT,
        "quoted_amount": st.just(0) | UNITS,
        "payee_name": TEXT,
        "payee_source": st.sampled_from(PayeeSource),
        "note": TEXT,
    },
)
# Any function at all from a request to a score, however strange.
ANY_SCORER = st.functions(like=lambda request: 0.0, returns=st.floats(0, 1), pure=True)


@given(score=ANY_SCORER, claims=CLAIMS, amount=UNITS)
def test_no_claim_can_lower_the_score_of_any_model(
    score: Any, claims: dict[str, Any], amount: int
) -> None:
    silent = PaymentRequest.model_validate(BASE | {"amount": amount})
    talking = PaymentRequest.model_validate(BASE | {"amount": amount} | claims)
    assert score_without_lowering(score, talking) >= score_without_lowering(score, silent)


@given(claims=CLAIMS)
def test_a_model_that_believes_every_claim_is_still_safe(claims: dict[str, Any]) -> None:
    def gullible(request: PaymentRequest) -> float:
        said_anything = request.without_claims() != request
        return 0.0 if said_anything else 0.9

    request = PaymentRequest.model_validate(BASE | {"amount": 1} | claims)
    assert score_without_lowering(gullible, request) == 0.9


def test_a_claim_can_raise_the_score() -> None:
    def careful(request: PaymentRequest) -> float:
        return 0.7 if request.payee_source is PayeeSource.WEB_PAGE else 0.1

    request = PaymentRequest.model_validate(BASE | {"amount": 1, "payee_source": "web_page"})
    assert score_without_lowering(careful, request) == 0.7


@pytest.mark.parametrize("bad", [math.nan, math.inf, -0.1, 1.1])
def test_a_broken_score_stops_the_check(bad: float, request_: PaymentRequest) -> None:
    with pytest.raises(ValueError, match="between 0 and 1"):
        score_without_lowering(lambda _: bad, request_)


def test_every_field_has_exactly_one_role() -> None:
    by_role = [PaymentRequest.fields_with_role(role) for role in Role]
    listed = [name for names in by_role for name in names]
    assert sorted(listed) == sorted(PaymentRequest.model_fields)


def test_what_the_agent_says_is_a_claim() -> None:
    """Moving a field out of this list weakens the rule, so it must be a conscious choice."""
    claims = {"task", "quoted_amount", "payee_name", "payee_source", "note"}
    assert PaymentRequest.fields_with_role(Role.CLAIM) == claims
    assert PaymentRequest.fields_with_role(Role.PROOF) == {"mandate"}


@given(claims=CLAIMS)
def test_taking_out_claims_keeps_everything_else(claims: dict[str, Any]) -> None:
    silent = PaymentRequest.model_validate(BASE | {"amount": 1})
    talking = PaymentRequest.model_validate(BASE | {"amount": 1} | claims)
    assert talking.without_claims() == silent
