"""Show what Tillkeeper would have done with somebody's own past payments.

The payments go through the live rules and the live risk model in the order of time, so nothing is
known before it happened. The report says what would have been stopped, how much work that would
have been for a person, and what it would have meant in money.

Past payments cannot show everything. If a payment had been stopped, the agent might have done
something else. And a file rarely says what the agent was told or where a payee came from.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from math import ceil
from typing import Annotated

from pydantic import PlainSerializer

from tillkeeper.adapters import CannotRead
from tillkeeper.contracts import Policy, Reason, ReasonCode, Verdict, find_asset
from tillkeeper.contracts.assets import ASSETS
from tillkeeper.contracts.types import Contract, Name, Share, show_money
from tillkeeper.own_data import OWNER, OwnData, Row
from tillkeeper.replay import Answer, OwnerDesk, Replay
from tillkeeper.risk.decide import Costs, costs_for
from tillkeeper.risk.model import RiskModel
from tillkeeper.service.rules import value_of

FEWEST = 40
"""Payments that we need to learn limits from the file itself."""
LEARN_FROM = 0.25
"""The first part of the file sets the limits, if the owner gives none. It is not judged."""
SHOW = 20
ANSWERS_AFTER = timedelta(minutes=10)
"""An assumption: how long a person takes to answer."""
CENT = Decimal("0.01")
AFTER_A_NO = frozenset({ReasonCode.PAYEE_REFUSED, ReasonCode.AGENT_REFUSED})
"""Blocked because a person said no to a payment before. That person could have been wrong too."""


def cash(amount: Decimal) -> str:
    """Write cents, but keep the digits of smaller amounts."""
    return f"{amount:.2f}" if not amount or abs(amount) >= CENT else show_money(amount)


Cash = Annotated[Decimal, PlainSerializer(cash, return_type=str)]
"""An amount in a report: always with cents, so that a list of them is easy to read."""


class Count(Contract):
    """Some payments, and what they add up to in the owner's currency."""

    payments: int
    amount: Cash


class ByReason(Contract):
    """How often one reason stopped a payment."""

    code: ReasonCode
    text: str
    """The sentence for the first of these payments. Others can have other numbers in it."""
    payments: int
    amount: Cash


class ByAgent(Contract):
    """What one agent paid, and how much of it would have been stopped."""

    agent: str
    all: Count
    stopped: Count


class Example(Count):
    """What would have been held or blocked for one agent, one payee and one day.

    The answer and its reason are those of the largest payment. The others can have another one.
    """

    row: int
    """The row of the largest one in the file."""
    at: datetime
    agent: str
    payee: str
    decision: Verdict
    reason: str
    bad: bool | None


class Work(Contract):
    """What people would have had to do."""

    questions: int
    minutes: float
    questions_a_week: float


class MoneyEffect(Contract):
    """What it would have meant in money, if the file says which payments were bad."""

    bad: Count
    kept: Cash
    """Bad money that would not have left."""
    questions_cost: Cash
    stops_cost: Cash
    """What it costs to stop payments that were fine."""
    result: Cash
    """What is left of `kept` after the costs. It can be less than zero."""


class Unknown(Contract):
    """The two ends of the range, if the file does not say which payments were bad."""

    if_all_were_bad: Cash
    """The money that would not have left, if every stopped payment was bad."""
    if_all_were_fine: Cash
    """What the questions and stops would have cost, if every stopped payment was fine."""


class OwnReport(Contract):
    """What Tillkeeper would have done."""

    label: str = "Your own data"
    payments: int
    """How many were judged."""
    learned_from: int
    """How many of the first payments only set the limits."""
    repeated: int
    """Requests with the number of an earlier one. They got the same answer, and no new payment."""
    skipped: int
    """Rows that we could not read."""
    problems: tuple[str, ...]
    first: datetime
    last: datetime
    agents: int
    payees: int
    currency: str
    total: Cash
    answers: dict[Verdict, Count]
    reasons: tuple[ByReason, ...]
    by_agent: tuple[ByAgent, ...]
    work: Work
    money: MoneyEffect | None
    range: Unknown | None
    examples: tuple[Example, ...]
    """Where the most money would have been stopped."""
    limits: Name
    """Where the limits came from: "your_policy" or "your_past"."""
    per_payment: Cash | None
    per_day: Cash | None
    assumptions: tuple[str, ...]


@dataclass
class _Sum:
    payments: int = 0
    amount: Decimal = Decimal(0)

    def add(self, amount: Decimal) -> None:
        self.payments += 1
        self.amount += amount

    def show(self) -> Count:
        return Count(payments=self.payments, amount=(self.amount))


@dataclass
class _Notes:
    """Everything that we count on the way."""

    answers: dict[Verdict, _Sum] = field(default_factory=lambda: {v: _Sum() for v in Verdict})
    reasons: dict[ReasonCode, tuple[Reason, _Sum]] = field(default_factory=dict)
    agents: dict[str, tuple[_Sum, _Sum]] = field(
        default_factory=lambda: defaultdict(lambda: (_Sum(), _Sum()))
    )
    stopped: list[tuple[Decimal, Row, Answer]] = field(default_factory=list)
    questions: int = 0
    repeated: int = 0
    bad: _Sum = field(default_factory=_Sum)
    bad_by: dict[Verdict, Decimal] = field(default_factory=lambda: defaultdict(Decimal))
    stops: dict[tuple[Verdict, bool], set[object]] = field(default_factory=lambda: defaultdict(set))
    """What was stopped, by answer and by if it was bad. An agent that wants to pay the same payee
    many times on one day counts once, because a person looks into it once."""

    def add(self, row: Row, amount: Decimal, answer: Answer) -> None:
        verdict = answer.verdict
        self.answers[verdict].add(amount)
        self.agents[row.agent][0].add(amount)
        self.questions += answer.asked
        first = answer.reasons[0] if answer.reasons else None
        if row.bad:
            self.bad.add(amount)
            by_person = first is not None and first.code in AFTER_A_NO
            self.bad_by[Verdict.HOLD if by_person else verdict] += amount
        self.stops[verdict, bool(row.bad)].add((row.agent, row.payee, row.past.at.date()))
        if verdict is Verdict.ALLOW:
            return
        self.agents[row.agent][1].add(amount)
        self.stopped.append((amount, row, answer))
        if first is not None:
            self.reasons.setdefault(first.code, (first, _Sum()))[1].add(amount)


def _worth(row: Row, policy: Policy) -> Decimal:
    return value_of(row.past.request, policy) or Decimal(0)


def limits_from(rows: Sequence[Row]) -> Policy:
    """Set limits the way a careful owner might, from what was normal so far.

    One payment may be twice as large as the largest so far, and 24 hours may cost three times as
    much as the busiest day. A person looks at payments above the largest one so far.
    """
    seen = {(row.past.request.network, row.past.request.asset) for row in rows}
    currencies = {a.currency for a in ASSETS if (a.network, a.asset) in seen}
    if len(currencies) != 1:
        raise CannotRead("the file has several currencies. Give a policy with a rate for each")
    days: dict[object, Decimal] = defaultdict(Decimal)
    largest = Decimal(0)
    for row in rows:
        asset = find_asset(row.past.request.network, row.past.request.asset)
        amount = asset.amount(row.past.request.amount) if asset else Decimal(0)
        largest = max(largest, amount)
        days[row.past.at.date()] += amount
    return Policy.model_validate(
        {
            "version": 1,
            "currency": currencies.pop(),
            "limits": {
                "per_payment": show_money(2 * largest),
                "windows": [{"hours": 24, "amount": show_money(3 * max(days.values()))}],
            },
            "approval": {"above": show_money(largest)},
            "assets": [{"network": network, "asset": asset} for network, asset in sorted(seen)],
        }
    )


def report_on(data: OwnData, model: RiskModel | None, policy: Policy | None = None) -> OwnReport:
    """Send every payment through the live rules, in order, and write the report."""
    rows, learned = data.rows, 0
    own_policy = policy is not None
    if policy is None:
        if len(rows) < FEWEST:
            raise CannotRead(
                f"to learn limits we need at least {FEWEST} payments. Or give a policy"
            )
        learned = ceil(len(rows) * LEARN_FROM)
        _one_currency(rows)
        policy = limits_from(rows[:learned])
    known = {id(row.past): row for row in rows}
    replay = Replay(
        OWNER,
        policy,
        person=lambda past: not known[id(past)].bad,
        answers_after=ANSWERS_AFTER,
        desk=OwnerDesk(model, policy) if model else None,
        costs=costs_for(policy),
    )
    for row in rows[:learned]:
        replay.let_through(row.past)
    notes = _Notes()
    for row in rows[learned:]:
        answer = replay.ask(row.past)
        if answer.known or answer.error is not None:
            notes.repeated += 1
        else:
            notes.add(row, _worth(row, policy), answer)
    return _write(data, rows[learned:], notes, policy, learned, own_policy=own_policy)


def _one_currency(rows: Iterable[Row]) -> None:
    if len({(row.past.request.network, row.past.request.asset) for row in rows}) > 1:
        raise CannotRead("the file has several currencies. Give a policy with a rate for each")


def _write(
    data: OwnData,
    rows: Sequence[Row],
    notes: _Notes,
    policy: Policy,
    learned: int,
    *,
    own_policy: bool,
) -> OwnReport:
    costs = costs_for(policy)
    first, last = rows[0].past.at, rows[-1].past.at
    weeks = max((last - first) / timedelta(weeks=1), 1 / 7)
    minutes = notes.questions * costs.minutes_to_answer
    says_bad = any(row.bad is not None for row in rows)
    day = next((w.amount for w in policy.limits.windows if w.hours == 24), None)
    return OwnReport(
        payments=sum(s.payments for s in notes.answers.values()),
        learned_from=learned,
        repeated=notes.repeated,
        skipped=data.skipped,
        problems=data.problems,
        first=first,
        last=last,
        agents=len({row.agent for row in rows}),
        payees=len({row.payee for row in rows}),
        currency=policy.currency,
        total=sum((s.amount for s in notes.answers.values()), Decimal(0)),
        answers={verdict: found.show() for verdict, found in notes.answers.items()},
        reasons=tuple(
            ByReason(code=code, text=reason.text, **found.show().model_dump())
            for code, (reason, found) in sorted(
                notes.reasons.items(), key=lambda item: -item[1][1].payments
            )
        ),
        by_agent=tuple(
            ByAgent(agent=name, all=everything.show(), stopped=stopped.show())
            for name, (everything, stopped) in sorted(
                notes.agents.items(), key=lambda item: -item[1][0].amount
            )[:SHOW]
        ),
        work=Work(
            questions=notes.questions,
            minutes=round(minutes, 1),
            questions_a_week=round(notes.questions / weeks, 1),
        ),
        money=_effect(notes, costs) if says_bad else None,
        range=None if says_bad else _range(notes, costs),
        examples=_examples(notes.stopped),
        limits="your_policy" if own_policy else "your_past",
        per_payment=policy.limits.per_payment,
        per_day=day,
        assumptions=_assumptions(costs, policy.currency),
    )


def _examples(stopped: Iterable[tuple[Decimal, Row, Answer]]) -> tuple[Example, ...]:
    """Put payments together that a person would look into together, and show the largest sums."""
    together: dict[object, list[tuple[Decimal, Row, Answer]]] = defaultdict(list)
    for found in stopped:
        row = found[1]
        together[row.agent, row.payee, row.past.at.date(), row.bad].append(found)
    examples = []
    for group in together.values():
        _, row, answer = max(group, key=lambda found: (found[0], -found[1].number))
        examples.append(
            Example(
                payments=len(group),
                amount=sum((amount for amount, _, _ in group), Decimal(0)),
                row=row.number,
                at=row.past.at,
                agent=row.agent,
                payee=row.payee,
                decision=answer.verdict,
                reason=answer.reasons[0].text if answer.reasons else "",
                bad=row.bad,
            )
        )
    return tuple(sorted(examples, key=lambda one: (-one.amount, one.row))[:SHOW])


def _money(value: float) -> Decimal:
    return Decimal(repr(round(value, 2)))


def _asking(notes: _Notes, costs: Costs) -> float:
    return notes.questions * costs.minutes_to_answer * costs.person_minute


def _stopping(notes: _Notes, costs: Costs) -> float:
    blocked, held = (len(notes.stops[v, False]) for v in (Verdict.BLOCK, Verdict.HOLD))
    return (blocked + held * costs.unanswered_share) * costs.stopped_task


def _effect(notes: _Notes, costs: Costs) -> MoneyEffect:
    """Work out what we expect, with a person who misses some questions and some fraud."""
    unanswered = costs.unanswered_share
    not_paid = unanswered + (1 - unanswered) * costs.person_sees_it
    kept = float(notes.bad_by[Verdict.BLOCK]) + float(notes.bad_by[Verdict.HOLD]) * not_paid
    stops, asking = _stopping(notes, costs), _asking(notes, costs)
    return MoneyEffect(
        bad=notes.bad.show(),
        kept=_money(kept),
        questions_cost=_money(asking),
        stops_cost=_money(stops),
        result=_money(kept - asking - stops),
    )


def _range(notes: _Notes, costs: Costs) -> Unknown:
    held, blocked = notes.answers[Verdict.HOLD], notes.answers[Verdict.BLOCK]
    return Unknown(
        if_all_were_bad=(held.amount + blocked.amount),
        if_all_were_fine=_money(_asking(notes, costs) + _stopping(notes, costs)),
    )


def _assumptions(costs: Costs, currency: str) -> tuple[str, ...]:
    missed: Share = costs.unanswered_share
    return (
        f"A question takes a person {costs.minutes_to_answer:g} minutes, and a minute costs"
        f" {costs.person_minute:g} {currency}.",
        f"Nobody answers {missed:.0%} of the questions in time. Then nothing is paid.",
        f"A person who answers recognises {costs.person_sees_it:.0%} of the bad payments.",
        f"To stop a payment that was fine costs {costs.stopped_task:g} {currency}. If an agent"
        " wants to pay the same payee many times on one day, that counts once.",
        "The agent does nothing else after a stop. A real one might try again.",
    )


def show_report(report: OwnReport) -> str:
    """Write the report as plain text."""
    days = (report.last - report.first).days + 1

    def money(amount: Decimal | None) -> str:
        return "no limit" if amount is None else f"{cash(amount)} {report.currency}"

    lines = [
        f"{report.label}: {report.payments:,} payments of {money(report.total)}, by"
        f" {report.agents} agents to {report.payees} payees, in {days} days"
    ]
    if report.learned_from:
        lines.append(
            f"The first {report.learned_from:,} payments only set the limits: "
            f"{money(report.per_payment)} for one payment and {money(report.per_day)} in 24 hours."
        )
    if report.repeated:
        lines.append(f"{report.repeated:,} more had the number of an earlier one, so count once.")
    if report.skipped:
        lines += [f"{report.skipped:,} rows could not be read:"]
        lines += [f"  {problem}" for problem in report.problems]
    lines.append("")
    for verdict, words in (("allow", "Allowed"), ("hold", "Held"), ("block", "Blocked")):
        found = report.answers[Verdict(verdict)]
        lines.append(f"{words:<8} {found.payments:>8,}  {money(found.amount)}")
    if report.reasons:
        lines += ["", "Why:"]
        lines += [f"  {r.payments:>6,}  {r.text}" for r in report.reasons]
    work = report.work
    lines += [
        "",
        f"Work for a person: {work.questions:,} questions, {work.questions_a_week:g} a week,"
        f" about {work.minutes:g} minutes in all",
    ]
    if (effect := report.money) is not None:
        lines += [
            f"Bad payments in the file: {effect.bad.payments:,}, {money(effect.bad.amount)}",
            f"  Would have been kept: {money(effect.kept)}",
            f"  Cost of the questions: {money(effect.questions_cost)}",
            f"  Cost of stopping good payments: {money(effect.stops_cost)}",
            f"  In all: {money(effect.result)}",
        ]
    elif (ends := report.range) is not None:
        lines += [
            "The file does not say which payments were bad. So there is only a range:",
            f"  If all stopped payments were bad, {money(ends.if_all_were_bad)} would be kept.",
            f"  If all were fine, stopping them would cost {money(ends.if_all_were_fine)}.",
        ]
    if report.examples:
        lines += ["", "Where the most money would have been stopped:"]
        lines += [
            f"  {e.at.date()}, {e.payments} x {e.payee}: {money(e.amount)}."
            f" The largest, in row {e.row}: {e.decision.value}. {e.reason}"
            for e in report.examples[:5]
        ]
    return "\n".join([*lines, "", "What we assume:", *(f"  {a}" for a in report.assumptions)])
