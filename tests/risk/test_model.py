"""The risk of a payment: the answer and the reasons."""

import math
from datetime import timedelta
from typing import Any

import pytest

from tests.risk.test_features import OTHER, START, around, ask, regular
from tillkeeper.contracts import ReasonCode, Verdict
from tillkeeper.risk.explain import CAUSES, Seen
from tillkeeper.risk.features import NAMES, read_features
from tillkeeper.risk.memory import PayeeFacts, PriceFacts
from tillkeeper.risk.model import read_model
from tillkeeper.risk.trees import FORMAT, BadModelError


def simple_model(**changes: Any) -> dict[str, Any]:
    """A model that adds one number: 1 if the feature is above the limit, else 0."""

    def tree(name: str, limit: float) -> dict[str, list[Any]]:
        return {
            "feature": [NAMES.index(name), -1, -1],
            "limit": [limit, 0.0, 0.0],
            "low": [1, 0, 0],
            "high": [2, 0, 0],
            "unknown_low": [True, False, False],
            "value": [0.1, 0.0, 1.0],
        }

    return {
        "format": FORMAT,
        "version": "test",
        "features": list(NAMES),
        "hold_at": 1.0,
        "block_at": 2.0,
        "scale": [[0.0, -6.0], [2.0, 2.0]],
        "trees": [tree("site_payee_changed", 0.5), tree("over_quote", 0.2)],
    } | changes


def test_the_answer_follows_the_two_limits() -> None:
    model = read_model(simple_model())
    known = ask(resource="https://shop.example/maps")
    moved = ask(payee=OTHER, resource="https://shop.example/maps")
    dearer = ask(payee=OTHER, resource="https://shop.example/maps", quoted_amount=5_000)
    risks = [model.judge(r, regular(), around()) for r in (known, moved, dearer)]
    assert [r.verdict for r in risks] == [Verdict.ALLOW, Verdict.HOLD, Verdict.BLOCK]
    assert [[x.code for x in r.reasons] for r in risks] == [
        [],
        [ReasonCode.PAYEE_CHANGED],
        [ReasonCode.PAYEE_CHANGED, ReasonCode.PRICE_ABOVE_QUOTE],
    ]
    assert risks[0].chance < risks[1].chance < risks[2].chance


def test_a_score_without_a_known_cause_still_gets_a_reason() -> None:
    tree = simple_model()["trees"][0]
    tree["feature"][0] = NAMES.index("agent_count")
    risk = read_model(simple_model(trees=[tree])).judge(ask(), regular(), around())
    assert [r.code for r in risk.reasons] == [ReasonCode.MODEL_RISK]


def test_reasons_are_true_sentences() -> None:
    memory = regular()
    facts = around(
        0.04,
        payee=PayeeFacts(others=0, first_seen=START + 3600 * 28, linked=3),
        price=PriceFacts(0.01, 5),
    )
    request = ask(40_000, payee=OTHER, resource="https://shop.example/maps", quoted_amount=10_000)
    seen = Seen(request, memory, facts, read_features(request, memory, facts))
    true = {c.code: values for c in CAUSES if (values := c.values(seen)) is not None}
    assert true[ReasonCode.NEW_PAYEE] == {"ago": timedelta(hours=2)}
    assert true[ReasonCode.PAYEES_LINKED] == {"count": 4, "window": timedelta(days=7)}
    assert true[ReasonCode.PRICE_ABOVE_QUOTE] == {"ratio": pytest.approx(4)}
    assert true[ReasonCode.PRICE_ABOVE_USUAL] == {"ratio": pytest.approx(4)}
    assert not {ReasonCode.PAYEE_LOOKALIKE, ReasonCode.EXPECTED_FREE} & set(true)
    assert ReasonCode.PAYMENT_LOOP not in true
    assert ReasonCode.NEVER_PAID not in true  # The age of the payee says more.


def test_a_payment_that_the_agent_thought_was_free_says_so() -> None:
    memory, facts, request = regular(), around(0.04), ask(40_000, quoted_amount=0)
    seen = Seen(request, memory, facts, read_features(request, memory, facts))
    true = {c.code for c in CAUSES if c.values(seen) is not None}
    assert ReasonCode.EXPECTED_FREE in true
    assert ReasonCode.PRICE_ABOVE_QUOTE not in true


def test_every_cause_names_real_numbers_and_makes_a_sentence() -> None:
    assert {name for cause in CAUSES for name in cause.names} <= set(NAMES)
    assert len({cause.code for cause in CAUSES}) == len(CAUSES)


@pytest.mark.parametrize(
    "changes",
    [
        {"features": ["amount"]},
        {"hold_at": 3.0},
        {"hold_at": math.nan},
        {"scale": []},
    ],
)
def test_a_broken_model_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(BadModelError):
        read_model(simple_model(**changes))
