"""Choosing the answer that costs least, and what a person's answer counts for."""

import json
import tomllib
from collections.abc import Callable
from dataclasses import fields, replace
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tillkeeper.contracts import ReasonCode, Verdict, make_reason, read_policy
from tillkeeper.contracts.policy import CostSettings
from tillkeeper.risk.decide import (
    FILE,
    Choice,
    Costs,
    Question,
    State,
    costs_for,
    decide,
    read_costs,
    weigh,
    what_to_ask,
)
from tillkeeper.risk.explain import Covers
from tillkeeper.risk.model import Risk

ROOT = Path(__file__).parents[2]
ORDER = [Verdict.ALLOW, Verdict.HOLD, Verdict.BLOCK]
SHOP, OTHER = "0x" + "c1" * 20, "0x" + "c2" * 20
CHANCE, MONEY = st.floats(0, 1), st.floats(0, 1e6)
POINTS = st.sets(st.sampled_from([Covers.PAYEE, Covers.AGENT]), min_size=1).map(frozenset)
QUESTIONS = st.lists(
    st.builds(
        Question,
        question_id=st.just("que_1"),
        covers=st.sampled_from(Covers),
        payee=st.sampled_from([SHOP, OTHER]),
        amount=MONEY,
        chance=CHANCE,
        state=st.sampled_from(State),
    ),
    max_size=4,
)
COSTS = st.builds(
    Costs,
    person_minute=st.floats(0, 100),
    minutes_to_answer=st.floats(0, 60),
    unanswered_share=st.floats(0, 1),
    person_sees_it=st.floats(0, 1),
    stopped_task=st.floats(0, 1000),
    follow_up_share=st.floats(0, 1),
)
WORST = replace(read_costs(), follow_up_share=1.0)
"""One bad payment, and the thief takes all that is left. What we ship is less strict."""
NOW = Question("que_1", Covers.PAYEE, SHOP, amount=0.02, chance=0.4)
ABOUT_AGENT = replace(NOW, covers=Covers.AGENT)


def model(
    chance: float, *points_at: Covers, reason: ReasonCode = ReasonCode.PAYEE_CHANGED
) -> Callable[[Callable[[float], Verdict]], Risk]:
    """A model that always gives this chance."""

    def ask(choose: Callable[[float], Verdict]) -> Risk:
        verdict = choose(chance)
        if verdict is Verdict.ALLOW:
            return Risk(chance)
        return Risk(chance, verdict, (make_reason(reason),), frozenset(points_at or {Covers.PAYEE}))

    return ask


def ask_about(chance: float, *questions: Question, amount: float = 0.02, **more: Covers) -> Choice:
    ask = model(chance, *more.values())
    return decide(ask, SHOP, amount, 10.0, WORST, questions)


def test_every_cost_has_a_reason_and_a_source() -> None:
    items = tomllib.loads(FILE.read_text())
    assert set(items) == {f.name for f in fields(Costs)} == set(CostSettings.model_fields)
    for item in items.values():
        assert item["why"]
        assert item["source"].startswith(("assumption", "simulated: results/")) or (
            "https://" in item["source"]
        )


def test_the_share_that_follows_a_loss_is_the_one_we_measured() -> None:
    measured = json.loads((ROOT / "results/money.json").read_text())["what_follows"]
    assert read_costs().follow_up_share == round(measured["share_of_what_was_left"], 3)


@pytest.mark.parametrize(
    ("budget", "chance", "answer"),
    [
        # An agent that can lose half a dollar a day is not worth anybody's time.
        (0.5, 0.5, Verdict.ALLOW),
        (0.5, 0.97, Verdict.BLOCK),
        (10.0, 0.1, Verdict.ALLOW),
        (10.0, 0.5, Verdict.HOLD),
        (10.0, 0.9, Verdict.BLOCK),
        # One that can lose a thousand is.
        (1000.0, 0.01, Verdict.HOLD),
    ],
)
def test_the_money_at_risk_decides_when_to_ask(
    budget: float, chance: float, answer: Verdict
) -> None:
    assert weigh(chance, 0.02, budget, WORST).cheapest is answer


def test_with_our_own_costs_only_large_budgets_are_worth_a_question() -> None:
    def ever_asks(budget: float) -> bool:
        steps = (weigh(n / 1000, 0.02, budget, read_costs()).cheapest for n in range(1001))
        return Verdict.HOLD in steps

    assert not ever_asks(10.0)
    assert ever_asks(1000.0)
    assert weigh(1.0, 0.02, 10.0, read_costs()).cheapest is Verdict.BLOCK


@given(low=CHANCE, high=CHANCE, amount=MONEY, budget=MONEY, costs=COSTS, asked=st.booleans())
def test_a_higher_chance_never_gives_a_softer_answer(
    low: float, high: float, amount: float, budget: float, costs: Costs, asked: bool
) -> None:
    low, high = sorted((low, high))
    answers = [weigh(p, amount, budget, costs, asked=asked) for p in (low, high)]
    # Two answers can cost the same but for rounding. Then either is fine.
    costs_now = sorted((answers[1].allow, answers[1].hold, answers[1].block))
    if costs_now[1] - costs_now[0] > 1e-6 * (1 + costs_now[1]):
        before, after = (ORDER.index(a.cheapest) for a in answers)
        assert after >= before


@given(
    silent=CHANCE,
    louder=CHANCE,
    points=POINTS,
    more=POINTS,
    amount=st.floats(0.001, 100),
    left=MONEY,
    questions=QUESTIONS,
)
def test_words_never_give_a_softer_answer_whatever_a_person_said(
    silent: float,
    louder: float,
    points: frozenset[Covers],
    more: frozenset[Covers],
    amount: float,
    left: float,
    questions: list[Question],
) -> None:
    """The trust rule. The model scores a request with and without its text, so text can only add
    to the chance and to what the reasons point at.
    """
    costs = read_costs()
    plain = decide(model(silent, *points), SHOP, amount, left, costs, questions)
    talking = decide(
        model(max(silent, louder), *points, *more), SHOP, amount, left, costs, questions
    )
    assert ORDER.index(talking.risk.verdict) >= ORDER.index(plain.risk.verdict)


def test_payments_to_a_payee_that_we_ask_about_wait_for_the_same_answer() -> None:
    held = ask_about(0.4, NOW)
    assert (held.risk.verdict, held.question) == (Verdict.HOLD, NOW)
    harmless = ask_about(0.001, NOW)
    assert harmless.question is NOW, "until we know, the next payment there is no safer"
    elsewhere = ask_about(0.4, replace(NOW, payee=OTHER))
    assert (elsewhere.risk.verdict, elsewhere.question) == (Verdict.HOLD, None)


def test_a_yes_counts_for_the_payee_but_not_for_larger_payments() -> None:
    yes = replace(NOW, state=State.APPROVED)
    assert ask_about(0.6, yes).risk.verdict is Verdict.ALLOW
    assert ask_about(0.9, yes).risk.verdict is Verdict.ALLOW, "a person knows better"
    larger = ask_about(0.6, yes, amount=0.03)
    assert (larger.risk.verdict, larger.question) == (Verdict.HOLD, None)


def test_a_no_blocks_the_payee() -> None:
    blocked = ask_about(0.001, replace(NOW, state=State.REFUSED))
    assert blocked.risk.verdict is Verdict.BLOCK
    assert blocked.risk.reasons[0].code is ReasonCode.PAYEE_REFUSED


def test_an_answer_about_the_agent_says_nothing_about_a_strange_payee() -> None:
    yes = replace(ABOUT_AGENT, state=State.APPROVED)
    assert ask_about(0.5, yes, about=Covers.AGENT).risk.verdict is Verdict.ALLOW
    assert ask_about(0.5, yes, about=Covers.PAYEE).risk.verdict is Verdict.HOLD
    both = ask_about(0.5, yes, about=Covers.AGENT, too=Covers.PAYEE)
    assert both.risk.verdict is Verdict.HOLD


@pytest.mark.parametrize("covers", [Covers.AGENT, Covers.PAYEE])
def test_the_larger_of_two_yeses_counts(covers: Covers) -> None:
    small = replace(NOW, covers=covers, state=State.APPROVED, amount=0.01)
    large = replace(small, amount=0.02)
    for order in ((small, large), (large, small)):
        assert ask_about(0.5, *order, about=covers).risk.verdict is Verdict.ALLOW


def test_after_a_no_about_the_agent_we_block_instead_of_asking_again() -> None:
    no = replace(ABOUT_AGENT, state=State.REFUSED)
    blocked = ask_about(0.5, no, about=Covers.AGENT)
    assert blocked.risk.verdict is Verdict.BLOCK
    assert blocked.risk.reasons[0].code is ReasonCode.AGENT_REFUSED
    assert ask_about(0.01, no, about=Covers.AGENT).risk.verdict is Verdict.ALLOW


def test_what_a_question_is_about() -> None:
    assert what_to_ask(Risk(0.5, points_at=frozenset({Covers.AGENT}))) is Covers.AGENT
    both = Risk(0.5, points_at=frozenset({Covers.AGENT, Covers.PAYEE}))
    assert what_to_ask(both) is Covers.PAYEE


def test_an_owner_can_set_costs_and_another_currency() -> None:
    policy = """
        version = 1
        currency = "EUR"
        limits = { windows = [{ hours = 24, amount = "10" }] }
        assets = [{ network = "card", asset = "USD" }]
        rates = { USD = "0.5" }
        costs = { stopped_task = "3", unanswered_share = 0.5 }
    """
    costs, usual = costs_for(read_policy(policy)), read_costs()
    assert costs.person_minute == usual.person_minute / 2
    assert (costs.stopped_task, costs.unanswered_share) == (3.0, 0.5)
    assert costs.minutes_to_answer == usual.minutes_to_answer


@pytest.mark.parametrize("change", [{"person_minute": -1}, {"follow_up_share": 1.1}])
def test_impossible_costs_are_refused(change: dict[str, float]) -> None:
    with pytest.raises(ValueError, match=next(iter(change))):
        replace(read_costs(), **change)
