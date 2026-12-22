"""Choose between allow, hold and block by what each is expected to cost.

A person's time costs more than most agent payments. So a question about one payment of a cent is
never worth it. But a bad payment is seldom alone: whoever got one through can take what is left
of the budget. That is the money at risk, and it can well be worth a question. The answer then
counts for the payee or the agent as a whole, not for one payment.
"""

import math
import tomllib
from collections.abc import Callable, Collection
from dataclasses import dataclass, fields, replace
from datetime import timedelta
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Self

from tillkeeper.contracts import Policy, ReasonCode, Verdict, make_reason
from tillkeeper.risk.explain import Covers
from tillkeeper.risk.model import Risk

FILE = Path(__file__).with_name("costs.toml")
ANSWER_COUNTS_FOR = timedelta(hours=24)
"""An answer about a payee or an agent counts for this long."""
ABOUT_A_PAYEE = frozenset({Covers.PAYEE, Covers.NEW_PAYEE})


@dataclass(frozen=True, slots=True)
class Costs:
    """What each kind of mistake costs, in the owner's currency. `costs.toml` explains each."""

    person_minute: float
    minutes_to_answer: float
    unanswered_share: float
    person_sees_it: float
    stopped_task: float
    follow_up_share: float

    def __post_init__(self) -> None:
        """Refuse numbers that make no sense."""
        for field in fields(self):
            value = getattr(self, field.name)
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{field.name} must be zero or more")
        for name in ("unanswered_share", "person_sees_it", "follow_up_share"):
            if getattr(self, name) > 1:
                raise ValueError(f"{name} is a share, so at most 1")

    def times(self, rate: float) -> Self:
        """Return the same costs in another currency. Shares and minutes stay as they are."""
        return type(self)(
            self.person_minute * rate,
            self.minutes_to_answer,
            self.unanswered_share,
            self.person_sees_it,
            self.stopped_task * rate,
            self.follow_up_share,
        )


@dataclass(frozen=True, slots=True)
class Expected:
    """What each answer is expected to cost."""

    allow: float
    hold: float
    block: float

    @property
    def cheapest(self) -> Verdict:
        """The answer that costs least. If two cost the same, the stricter one."""
        lowest = min(self.allow, self.hold, self.block)
        if self.block == lowest:
            return Verdict.BLOCK
        return Verdict.HOLD if self.hold == lowest else Verdict.ALLOW


@cache
def read_costs(path: Path = FILE) -> Costs:
    """Read the file with the costs."""
    items = tomllib.loads(path.read_text(encoding="utf-8"))
    return Costs(**{name: float(item["value"]) for name, item in items.items()})


def costs_for(policy: Policy) -> Costs:
    """Return the costs that count for this owner, in the owner's currency.

    `costs.toml` is in dollars. If the policy has no rate for dollars, we use its numbers as they
    are. They are rough guesses, so this is good enough.
    """
    dollar = 1.0 if policy.currency == "USD" else float(policy.rates.get("USD", 1))
    own = policy.costs.model_dump(exclude_none=True)
    return replace(
        read_costs().times(dollar), **{name: float(value) for name, value in own.items()}
    )


def weigh(
    chance: float, amount: float, budget_left: float, costs: Costs, *, asked: bool = False
) -> Expected:
    """Work out what each answer is expected to cost.

    `chance` is the chance of a loss, and `budget_left` is what the agent could still spend in the
    next 24 hours. With `asked`, a person was already asked about this payee or agent, so one more
    payment in the same question takes no extra time.
    """
    honest = 1 - chance
    at_risk = amount + costs.follow_up_share * max(0.0, budget_left - amount)
    stopped = costs.stopped_task
    question = 0.0 if asked else costs.person_minute * costs.minutes_to_answer
    answered = 1 - costs.unanswered_share
    return Expected(
        allow=chance * at_risk,
        hold=question
        + honest * costs.unanswered_share * stopped
        + chance * answered * (1 - costs.person_sees_it) * at_risk,
        block=honest * stopped,
    )


class State(StrEnum):
    """Where a question to a person stands."""

    OPEN = "open"
    APPROVED = "approved"
    REFUSED = "refused"


@dataclass(frozen=True, slots=True)
class Question:
    """Something that a person was asked about one agent. It is open, or the answer still counts."""

    question_id: str
    covers: Covers
    payee: str
    """Who was to be paid when the question came up."""
    amount: float
    """How much was to be paid. A "yes" does not count for larger payments."""
    chance: float
    """The chance of a loss that led to the question."""
    state: State = State.OPEN


def what_to_ask(risk: Risk) -> Covers:
    """Decide what a new question is about."""
    return Covers.AGENT if risk.points_at == {Covers.AGENT} else Covers.PAYEE


@dataclass(frozen=True, slots=True)
class Choice:
    """The answer to one payment, and the question that it belongs to."""

    risk: Risk
    question: Question | None = None
    """For a hold: an open question that covers this payment too, so nobody is asked twice.
    For a yes or a no: the earlier question whose answer decided this payment."""


type AskModel = Callable[[Callable[[float], Verdict]], Risk]
"""Asks the model about one payment. It gets a function that turns a chance into an answer."""


def decide(
    ask_model: AskModel,
    payee: str,
    amount: float,
    budget_left: float,
    costs: Costs,
    questions: Collection[Question] = (),
) -> Choice:
    """Decide about one payment, given what a person was asked and said about this agent.

    A person's answer counts more than the model. After a "no" about a payee, nothing goes there.
    After a "yes", payments go there, but none that is larger than the one that the person saw. The
    exact rules come on top of this, and no answer changes them.

    An answer about the agent counts only for payments that stand out for the same kind of reason,
    such as an unusual speed. It says nothing about a strange payee.
    """
    here = [q for q in questions if q.covers in ABOUT_A_PAYEE and q.payee == payee]
    for question in here:
        if question.state is State.REFUSED:
            risk = ask_model(lambda _: Verdict.BLOCK)
            return Choice(_because(ReasonCode.PAYEE_REFUSED, risk), question)
    for question in here:
        if question.state is State.APPROVED and amount <= question.amount:
            return Choice(ask_model(lambda _: Verdict.ALLOW), question)

    waiting = next((q for q in here if q.state is State.OPEN), None)
    # While we ask if this payee is fine, the next payment to it is no safer.
    at_least = waiting.chance if waiting else 0.0

    def cheapest(chance: float) -> Verdict:
        return weigh(
            max(chance, at_least), amount, budget_left, costs, asked=waiting is not None
        ).cheapest

    risk = ask_model(cheapest)
    if risk.verdict is Verdict.ALLOW:
        return Choice(risk)
    # If a person said yes twice, the larger amount counts.
    in_order = sorted(questions, key=lambda q: q.amount)
    about = {q.state: q for q in in_order if q.covers is Covers.AGENT}
    if Covers.AGENT in risk.points_at and (no := about.get(State.REFUSED)):
        blocked = replace(risk, verdict=Verdict.BLOCK)
        return Choice(_because(ReasonCode.AGENT_REFUSED, blocked), no)
    if waiting is None and what_to_ask(risk) is Covers.AGENT:
        if (yes := about.get(State.APPROVED)) and amount <= yes.amount:
            return Choice(Risk(risk.chance, numbers=risk.numbers), yes)
        waiting = about.get(State.OPEN)
    return Choice(risk, waiting if risk.verdict is Verdict.HOLD else None)


def _because(code: ReasonCode, risk: Risk) -> Risk:
    return replace(risk, reasons=(make_reason(code), *risk.reasons))
