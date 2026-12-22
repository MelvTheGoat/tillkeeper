"""Run the live rules over past payments, as if each one were asked for again.

Nothing here talks to a database, a signer or a chain. The rules are the ones that the service
runs, so a test on past payments tests the real thing.
"""

from collections import defaultdict, deque
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from heapq import heappop, heappush
from typing import Protocol

from tillkeeper.contracts import ErrorCode, PaymentRequest, Policy, Reason, Verdict
from tillkeeper.risk.model import Risk
from tillkeeper.service.budget import Line, levels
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
    value_of,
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

    def judge(self, past: Past) -> Risk:
        """Return the risk of a payment that is about to be made."""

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


@dataclass
class _Window:
    """Money that counts towards one rolling limit."""

    used: Decimal = Decimal(0)
    until: list[tuple[datetime, Decimal]] = field(default_factory=list)

    def at(self, now: datetime) -> Decimal:
        while self.until and self.until[0][0] <= now:
            self.used -= heappop(self.until)[1]
        return self.used

    def add(self, amount: Decimal, until: datetime) -> None:
        self.used += amount
        heappush(self.until, (until, amount))


class Replay:
    """Everything that one owner's service would remember."""

    def __init__(
        self,
        owner: str,
        policy: Policy,
        *,
        rules: Iterable[Rule] = RULES,
        person: Callable[[Past], bool] = lambda past: True,
        sanctioned: Collection[str] = (),
        retry_keys: bool = True,
        desk: Desk | None = None,
    ) -> None:
        """Set up one owner. Without `retry_keys`, every request counts as a new payment."""
        self._desk = desk
        self._owner, self._policy, self._rules = owner, policy, tuple(rules)
        self._person, self._sanctioned = person, sanctioned
        self._retry_keys = retry_keys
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
        facts = Facts(
            now=past.at,
            owner=self._owner,
            agent=past.agent,
            policy=self._policy,
            payee_sanctioned=request.payee in self._sanctioned,
            paid_before_at=self._first_payment(past),
            risk=self._desk.judge(past) if self._desk else None,
            lines=tuple(lines),
        )
        outcome = apply_rules(request, facts, self._rules)
        answer = Answer(outcome.verdict, outcome.reasons)
        self._answers[key] = (request, answer)
        said_yes = answer.verdict is Verdict.HOLD and self._person(past)
        if answer.verdict is Verdict.ALLOW or said_yes:
            self._pay(past, lines)
        return answer

    def _lines(self, past: Past) -> list[Line]:
        return [
            Line(
                applies_to,
                name,
                window := timedelta(hours=w.hours),
                w.amount,
                self._windows[name, window].at(past.at),
                Decimal(0),
            )
            for applies_to, name, limits in levels(self._policy, past.agent)
            for w in limits.windows
        ]

    def _pay(self, past: Past, lines: Iterable[Line]) -> None:
        amount = value_of(past.request, self._policy) or Decimal(0)
        for line in lines:
            # Money counts until we know that the payment failed, or until the window has passed.
            until = past.at + (SETTLE_BY + line.window if past.settled else KNOWN_AFTER)
            self._windows[line.agent, line.window].add(amount, until)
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


def _same(past: Past) -> tuple[object, ...]:
    r = past.request
    return past.agent, r.payee, r.resource, r.amount, r.asset, r.network


def when(seconds: float) -> datetime:
    """Turn seconds since 1970 into a time."""
    return datetime.fromtimestamp(seconds, UTC)
