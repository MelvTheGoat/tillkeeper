"""Run the live rules over past payments, as if each one were asked for again.

Nothing here talks to a database, a signer or a chain. The rules are the ones that the service
runs, so a test on past payments tests the real thing.
"""

from collections import defaultdict, deque
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from heapq import heappop, heappush
from typing import Protocol

from tillkeeper.contracts import ErrorCode, PaymentRequest, Policy, Reason, Verdict
from tillkeeper.risk.decide import (
    ANSWER_COUNTS_FOR,
    Choice,
    Costs,
    Question,
    State,
    decide,
)
from tillkeeper.risk.explain import Covers
from tillkeeper.risk.memory import (
    NO_PAYEE_FACTS,
    NO_PRICE_FACTS,
    AgentMemory,
    Around,
    over_quote,
)
from tillkeeper.risk.model import Risk, RiskModel
from tillkeeper.service.budget import DAY, Line, NewPayee, levels, most_it_could_lose
from tillkeeper.service.config import (
    LOOK_AGAIN,
    REPEAT_WINDOW,
    SETTLE_DELAY,
    SIGNATURE_LIFE,
    TOKEN_LIFE,
)
from tillkeeper.service.rules import (
    RULES,
    Facts,
    Rule,
    apply_rules,
    approval_limit,
    value_of,
    which_question,
)

SETTLE_BY = TOKEN_LIFE + SIGNATURE_LIFE
KNOWN_AFTER = SETTLE_BY + SETTLE_DELAY + LOOK_AGAIN
"""How long after a check we are sure to know if the payment went through."""


@dataclass(frozen=True, slots=True)
class Past:
    """One payment that an agent asked for in the past, and what came of it."""

    at: datetime
    agent: str
    """The agent that was logged in."""
    request: PaymentRequest
    settled: bool = True
    """The money moved."""
    reported: str | None = None
    """What the agent said about it later."""
    reported_at: datetime | None = None
    place: str | None = None
    """Where the request came from."""


class Desk(Protocol):
    """Judges the risk of past payments, and remembers those that were let through."""

    def judge(self, past: Past, choose: Callable[[float], Verdict] | None = None) -> Risk:
        """Return the risk of a payment that is about to be made.

        `choose` turns the chance of a loss into an answer.
        """

    def learn(self, past: Past) -> None:
        """Remember a payment that was let through."""


@dataclass(frozen=True, slots=True)
class Answer:
    """What Tillkeeper would have said."""

    verdict: Verdict
    reasons: tuple[Reason, ...] = ()
    known: bool = False
    """The same request came before, so it got the same answer and no new payment."""
    error: ErrorCode | None = None
    paid: bool = False
    """It was let through, by us or by a person."""
    asked: bool = False
    """A person had to look at it. Payments that join an open question take no extra time."""


@dataclass
class _Window:
    """Money that counts towards one rolling limit."""

    used: Decimal = Decimal(0)
    until: list[tuple[datetime, Decimal]] = field(default_factory=list)

    def at(self, now: datetime) -> Decimal:
        while self.until and self.until[0][0] <= now:
            self.used -= heappop(self.until)[1]
        return self.used

    def after(self, later: datetime) -> Decimal:
        return sum((amount for until, amount in self.until if until > later), Decimal(0))

    def add(self, amount: Decimal, until: datetime) -> None:
        self.used += amount
        heappush(self.until, (until, amount))


@dataclass
class _Question:
    """A question to a person, and what they will say about it."""

    question: Question
    answer_at: datetime
    says: bool | None
    """What the person will say. Empty if nobody will answer in time."""

    def at(self, now: datetime) -> Question | None:
        """Return the question as it stands now, or nothing if it no longer counts."""
        if now < self.answer_at:
            return self.question
        if self.says is None or now >= self.answer_at + ANSWER_COUNTS_FOR:
            return None
        return replace(self.question, state=State.APPROVED if self.says else State.REFUSED)

    def said(self, now: datetime) -> bool | None:
        """Return the answer, if there is one by now. It does not get old."""
        return self.says if now >= self.answer_at else None


class Replay:
    """Everything that one owner's service would remember."""

    def __init__(
        self,
        owner: str,
        policy: Policy,
        *,
        rules: Iterable[Rule] = RULES,
        person: Callable[[Past], bool | None] = lambda past: True,
        answers_after: timedelta = timedelta(0),
        sanctioned: Collection[str] = (),
        retry_keys: bool = True,
        desk: Desk | None = None,
        costs: Costs | None = None,
    ) -> None:
        """Set up one owner. Without `retry_keys`, every request counts as a new payment.

        With `costs`, the cheapest answer wins. Without, the risk model has two fixed limits.
        `person` says yes or no to a held payment, or nothing if nobody answers in time.
        """
        self._desk, self._costs, self._answers_after = desk, costs, answers_after
        self._questions: dict[str, list[_Question]] = defaultdict(list)
        self._owner, self._policy, self._rules = owner, policy, tuple(rules)
        self._person, self._sanctioned = person, sanctioned
        self._retry_keys = retry_keys
        self._new_payees = _Window()
        """Money that went to payees that no person had approved."""
        self._asked_about: dict[str, list[_Question]] = defaultdict(list)
        """For each payee: if a person was asked to approve it for good."""
        self._windows: dict[tuple[str | None, timedelta], _Window] = defaultdict(_Window)
        self._answers: dict[tuple[str, str], tuple[PaymentRequest, Answer]] = {}
        self._made: dict[tuple[object, ...], deque[Past]] = defaultdict(deque)

    def ask(self, past: Past) -> Answer:
        """Answer one payment. Give the payments in the order in which they were asked for."""
        request, key = past.request, (past.agent, past.request.retry_key)
        if self._retry_keys and key in self._answers:
            first, answer = self._answers[key]
            if first != request:
                return Answer(Verdict.BLOCK, error=ErrorCode.RETRY_KEY_REUSED)
            return Answer(answer.verdict, answer.reasons, known=True)
        lines = self._lines(past)
        questions = self._questions[past.agent]
        questions[:] = [q for q in questions if q.at(past.at)]
        known = [now for q in questions if (now := q.at(past.at))]
        choice, new_payee = self._judge(past, lines, known), self._new_payee(past)
        facts = Facts(
            now=past.at,
            owner=self._owner,
            agent=past.agent,
            policy=self._policy,
            payee_sanctioned=request.payee in self._sanctioned,
            paid_before_at=self._first_payment(past),
            risk=choice.risk if choice else None,
            lines=tuple(lines),
            new_payee=new_payee,
        )
        outcome = apply_rules(request, facts, self._rules)
        answer = Answer(outcome.verdict, outcome.reasons, paid=outcome.verdict is Verdict.ALLOW)
        if answer.verdict is Verdict.HOLD:
            joins, covers = which_question(outcome, choice, known, request.payee)
            yes, asked = self._ask_person(past, choice, joins, covers)
            answer = replace(answer, paid=yes, asked=asked)
        self._answers[key] = (request, answer)
        if answer.paid:
            is_new = new_payee is not None and answer.verdict is Verdict.ALLOW
            self._pay(past, lines, is_new=is_new)
        return answer

    def let_through(self, past: Past) -> None:
        """Remember a payment from before Tillkeeper. It was made, whatever we would have said."""
        self._pay(past, self._lines(past), is_new=False)

    def _judge(
        self, past: Past, lines: Sequence[Line], questions: Collection[Question]
    ) -> Choice | None:
        """Ask the risk model, and choose the cheapest answer if we know what mistakes cost."""
        desk = self._desk
        if desk is None:
            return None
        if self._costs is None:
            return Choice(desk.judge(past))
        return decide(
            lambda choose: desk.judge(past, choose),
            past.request.payee,
            float(value_of(past.request, self._policy) or 0),
            float(most_it_could_lose(lines)),
            self._costs,
            questions,
        )

    def _new_payee(self, past: Past) -> NewPayee | None:
        """Do what `budget.read_new_payee` does in the live service."""
        limit, payee = self._policy.approval.new_payees_per_day, past.request.payee
        amount = value_of(past.request, self._policy)
        if limit is None or amount is None or payee in self._policy.payees.allowed:
            return None
        answered = [q for q in self._asked_about[payee] if q.said(past.at) is not None]
        yes = [q.answer_at for q in answered if q.says and q.question.amount >= float(amount)]
        no = [q.answer_at for q in answered if not q.says]
        if yes and (not no or max(yes) > max(no)):
            return None
        refused = bool(no) and max(no) + ANSWER_COUNTS_FOR > past.at
        return NewPayee(limit, self._new_payees.at(past.at), refused)

    def _ask_person(
        self, past: Past, choice: Choice | None, joins: Question | None, covers: Covers
    ) -> tuple[bool, bool]:
        """Return if the payment is made in the end, and if a person had to look at it."""
        questions = self._questions[past.agent]
        if joins is not None:
            return bool(next(q.says for q in questions if q.question is joins)), False
        says = self._person(past)
        counts = covers in (Covers.PAYEE, Covers.AGENT) and self._costs is not None
        if counts or covers is Covers.NEW_PAYEE:
            question = Question(
                past.request.retry_key,
                covers,
                past.request.payee,
                float(value_of(past.request, self._policy) or 0),
                choice.risk.chance if choice else 0.0,
            )
            asked = _Question(question, past.at + self._answers_after, says)
            questions.append(asked)
            if covers is Covers.NEW_PAYEE:
                self._asked_about[past.request.payee].append(asked)
        return bool(says), says is not None

    def _lines(self, past: Past) -> list[Line]:
        return [
            Line(
                applies_to,
                name,
                window := timedelta(hours=w.hours),
                w.amount,
                (counts := self._windows[name, window]).at(past.at),
                counts.after(past.at + DAY) if window > DAY else Decimal(0),
            )
            for applies_to, name, limits in levels(self._policy, past.agent)
            for w in limits.windows
        ]

    def _pay(self, past: Past, lines: Iterable[Line], *, is_new: bool) -> None:
        amount = value_of(past.request, self._policy) or Decimal(0)
        for line in lines:
            # Money counts until we know that the payment failed, or until the window has passed.
            until = past.at + (SETTLE_BY + line.window if past.settled else KNOWN_AFTER)
            self._windows[line.agent, line.window].add(amount, until)
        if is_new:
            until = past.at + (SETTLE_BY + DAY if past.settled else KNOWN_AFTER)
            self._new_payees.add(amount, until)
        self._made[_same(past)].append(past)
        if self._desk:
            self._desk.learn(past)

    def _first_payment(self, past: Past) -> datetime | None:
        """Return when the same payment went through, if the agent said that it failed."""
        made = self._made[_same(past)]
        while made and made[0].at <= past.at - REPEAT_WINDOW:
            made.popleft()
        for first in reversed(made):
            said = first.reported_at is not None and first.reported_at <= past.at
            if said and first.reported == "payment_failed" and first.settled:
                return first.at
        return None


class OwnerDesk:
    """Judges payments with what the service of one owner knows: only that owner's own past.

    It has no view of a blockchain and no other owners to compare with.
    """

    def __init__(self, model: RiskModel, policy: Policy) -> None:
        """Set up the desk for one owner."""
        self._model, self._policy = model, policy
        self._memories: dict[str, AgentMemory] = defaultdict(AgentMemory)
        self._paid: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        """How often each agent paid each payee."""

    def judge(self, past: Past, choose: Callable[[float], Verdict] | None = None) -> Risk:
        """Return the risk of a payment that is about to be made."""
        request, limit = past.request, approval_limit(self._policy, past.agent)
        by_agent = self._paid.get(request.payee, {})
        others = sum(by_agent.values()) - by_agent.get(past.agent, 0)
        around = Around(
            at=past.at.timestamp(),
            usd=float(value_of(request, self._policy) or 0),
            approval_limit=None if limit is None else float(limit),
            place=past.place,
            payee=replace(NO_PAYEE_FACTS, owner_count=others),
            price=NO_PRICE_FACTS,
        )
        return self._model.judge(request, self._memories[past.agent], around, choose)

    def learn(self, past: Past) -> None:
        """Remember a payment that was let through."""
        request, usd = past.request, float(value_of(past.request, self._policy) or 0)
        at, quote = past.at.timestamp(), over_quote(request)
        memory = self._memories[past.agent]
        memory.learn(at, usd, request.payee, request.resource, past.place, quote)
        self._paid[request.payee][past.agent] += 1


def _same(past: Past) -> tuple[object, ...]:
    r = past.request
    return past.agent, r.payee, r.resource, r.amount, r.asset, r.network


def when(seconds: float) -> datetime:
    """Turn seconds since 1970 into a time."""
    return datetime.fromtimestamp(seconds, UTC)
