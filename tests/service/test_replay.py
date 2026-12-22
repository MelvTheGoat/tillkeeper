"""Past payments get the answers that the live service would give."""

import random
import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tests.service.conftest import AGENT, HELPER, PERSON, POLICY
from tillkeeper.contracts import (
    ErrorCode,
    PaymentRequest,
    Reason,
    ReasonCode,
    TillkeeperError,
    Verdict,
    make_reason,
    read_policy,
)
from tillkeeper.replay import Answer, Past, Replay
from tillkeeper.risk.decide import costs_for
from tillkeeper.risk.explain import Covers
from tillkeeper.risk.model import Risk, RiskModel
from tillkeeper.service import budget
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.owner import OwnerActions
from tillkeeper.service.rules import LIMITS, RULES

type Pay = Callable[..., PaymentRequest]
NOON = datetime(2026, 12, 1, 12, tzinfo=UTC)
SHOPS = ("0x" + "c1" * 20, "0x" + "c2" * 20, "0x000000000000000000000000000000000000dead")


def make(*, person: bool = True, limits_only: bool = False) -> Replay:
    return Replay(
        "acme",
        read_policy(POLICY),
        person=lambda _: person,
        rules=LIMITS if limits_only else RULES,
    )


def test_money_comes_back_when_the_window_has_passed(pay: Pay) -> None:
    keeper = make()
    for n in range(8):
        assert keeper.ask(_past(pay(0.4), minutes=n)).verdict is (
            Verdict.ALLOW if n < 7 else Verdict.BLOCK
        )
    assert keeper.ask(_past(pay(0.4), minutes=80)).verdict is Verdict.ALLOW


def test_a_failed_payment_frees_its_money_sooner(pay: Pay) -> None:
    keeper = make()
    for n in range(7):
        keeper.ask(replace(_past(pay(0.4), minutes=n), settled=False))
    assert keeper.ask(_past(pay(0.4), minutes=7)).verdict is Verdict.BLOCK
    assert keeper.ask(_past(pay(0.4), minutes=20)).verdict is Verdict.ALLOW


def test_a_refused_payment_uses_no_budget(pay: Pay) -> None:
    keeper = make(person=False)
    assert all(keeper.ask(_past(pay(0.8))).verdict is Verdict.HOLD for _ in range(20))
    keeper = make(person=True)
    assert [keeper.ask(_past(pay(0.8))).verdict for _ in range(4)][-1] is Verdict.BLOCK


def test_nobody_pays_twice_for_a_payment_that_seemed_to_fail(pay: Pay) -> None:
    keeper, soon = make(), NOON + timedelta(minutes=1)
    keeper.ask(replace(_past(pay()), reported="payment_failed", reported_at=soon))
    assert keeper.ask(_past(pay())).verdict is Verdict.ALLOW, "not reported yet"
    again = keeper.ask(_past(pay(), minutes=2))
    assert [r.code for r in again.reasons] == [ReasonCode.DUPLICATE_PAYMENT]
    assert keeper.ask(_past(pay(), minutes=10)).verdict is Verdict.ALLOW


def test_a_payment_that_really_failed_can_be_tried_again(pay: Pay) -> None:
    keeper = make()
    failed = replace(_past(pay()), settled=False, reported="payment_failed", reported_at=NOON)
    keeper.ask(failed)
    assert keeper.ask(_past(pay(), minutes=2)).verdict is Verdict.ALLOW


def test_limits_alone_do_not_look_at_who_asks(pay: Pay) -> None:
    other = _past(pay(agent="another"))
    assert make().ask(other).verdict is Verdict.BLOCK
    assert make(limits_only=True).ask(other).verdict is Verdict.ALLOW


class Desk:
    """A risk model that holds large payments, and notes what it is told."""

    def __init__(self) -> None:
        self.learned: list[int] = []

    def judge(self, past: Past, choose: Callable[[float], Verdict] | None = None) -> Risk:
        assert choose is None, "without costs, the model decides alone"
        large = past.request.amount > 100_000
        reasons = (make_reason(ReasonCode.MODEL_RISK),)
        return Risk(0.9, Verdict.HOLD, reasons) if large else Risk(0.1)

    def learn(self, past: Past) -> None:
        self.learned.append(past.request.amount)


@pytest.mark.parametrize("person", [True, False])
def test_a_model_learns_only_from_payments_that_are_let_through(pay: Pay, person: bool) -> None:
    desk = Desk()
    keeper = Replay("acme", read_policy(POLICY), person=lambda _: person, desk=desk)
    verdicts = [keeper.ask(_past(pay(dollars))).verdict for dollars in (0.01, 0.2, 5.0)]
    assert verdicts == [Verdict.ALLOW, Verdict.HOLD, Verdict.BLOCK]
    assert desk.learned == ([10_000, 200_000] if person else [10_000])


def _past(request: PaymentRequest, minutes: float = 0) -> Past:
    return Past(NOON + timedelta(minutes=minutes), "research-bot", request)


@pytest.mark.anyio
@pytest.mark.parametrize("seed", range(4))
async def test_the_live_service_gives_the_same_answers(
    checks: Checks, pay: Pay, pool: Pool, seed: int
) -> None:
    rng = random.Random(seed)  # noqa: S311 - only picks test payments
    keeper = make(person=False)
    made: list[tuple[Past, str]] = []
    for n in range(60):
        caller = rng.choice((AGENT, HELPER))
        parent = {"parent_agent": "research-bot"} if caller is HELPER else {}
        request = pay(
            rng.choice((0.01, 0.02, 0.2, 0.45, 0.7, 1.2)),
            agent=caller.agent,
            payee=rng.choices(SHOPS, (5, 5, 1))[0],
            note=rng.choice((None, None, None, "write to ada@example.com")),
            **parent,
        )
        if made and rng.random() < 0.1:
            request = rng.choice(made)[0].request
        elif made and rng.random() < 0.1:
            request = pay(0.03, agent=caller.agent, retry_key=rng.choice(made)[0].request.retry_key)
        past = Past(NOON + timedelta(milliseconds=n), request.agent, request)
        login = AGENT if request.agent == AGENT.agent else HELPER
        try:
            live = await checks.check(login, request)
        except TillkeeperError as error:
            codes = (keeper.ask(past).error, error.code)
            assert set(codes) == {ErrorCode.RETRY_KEY_REUSED}
            continue
        report = rng.choice((None, None, "payment_failed", "delivered"))
        if report and live.decision is Verdict.ALLOW:
            await checks.report(login, live.decision_id, report)
            settled = rng.random() < 0.5
            if settled:
                async with pool.acquire() as connection:
                    await budget.mark_spent(connection, live.decision_id)
            past = replace(past, settled=settled, reported=report, reported_at=past.at)
        # Nobody has answered the held payments, so they use no budget on either side.
        answer: Answer = keeper.ask(past)
        assert answer.verdict is live.decision, (n, request, live.reasons, answer.reasons)
        assert (
            answer.known
            or not answer.reasons
            or timeless(answer.reasons[:3]) == timeless(live.reasons)
        )
        made.append((past, live.decision_id))


def timeless(reasons: Sequence[Reason]) -> list[tuple[ReasonCode, str]]:
    """Leave out how long ago something was. A slow machine takes longer than the replay."""
    return [(r.code, re.sub(r"\b\d+ seconds? ago", "just now", r.text)) for r in reasons]


class TaskModel:
    """A risk model that reads the chance, and what is odd, from the task: "0.4 payee"."""

    version = "from the task"

    def judge(
        self,
        request: PaymentRequest,
        _memory: Any,
        _around: Any,
        choose: Callable[[float], Verdict],
    ) -> Risk:
        chance, odd = str(request.task).split()
        risk = Risk(float(chance), choose(float(chance)))
        if risk.verdict is Verdict.ALLOW:
            return risk
        reasons = (make_reason(ReasonCode.MODEL_RISK),)
        return replace(risk, reasons=reasons, points_at=frozenset({Covers(odd)}))


class TaskDesk:
    """The same model for the replay."""

    def judge(self, past: Past, choose: Callable[[float], Verdict] | None = None) -> Risk:
        assert choose is not None
        return TaskModel().judge(past.request, None, None, choose)

    def learn(self, past: Past) -> None:
        """Remember nothing."""


MORE_QUESTIONS = 'approval = { above = "0.50", new_payees_per_day = "0.06", times_quote = 1.5 }'


@pytest.mark.anyio
@pytest.mark.parametrize("seed", range(12))
async def test_the_live_service_asks_the_same_questions(
    pool: Pool, token_key: Ed25519PrivateKey, owner: OwnerActions, pay: Pay, seed: int
) -> None:
    """A person answers each question five payments later. They like the first shop only."""
    rng = random.Random(seed)  # noqa: S311 - only picks test payments
    text, shops = POLICY, SHOPS[:2]
    if seed % 2:
        text = POLICY.replace('approval = { above = "0.50" }', MORE_QUESTIONS)
        await owner.set_policy(PERSON, text)
    policy = read_policy(text)
    checks = Checks(pool, token_key, cast(RiskModel, TaskModel()))
    keeper = Replay(
        "acme",
        policy,
        person=lambda past: past.request.payee == shops[0],
        answers_after=timedelta(seconds=4.5),
        desk=TaskDesk(),
        costs=costs_for(policy),
    )
    waiting: dict[int, tuple[str, bool]] = {}
    seen = set()
    for n in range(60):
        if n in waiting:
            decision_id, yes = waiting.pop(n)
            await checks.answer(PERSON, decision_id, approve=yes)
        task = rng.choice(("0.01 payee", "0.4 payee", "0.4 agent", "0.97 payee"))
        quote = rng.choice((None, None, "8000"))
        request = pay(
            rng.choice((0.01, 0.02)), payee=rng.choice(shops), task=task, quoted_amount=quote
        )
        questions = await pool.fetchval("SELECT count(*) FROM questions")
        live = await checks.check(AGENT, request)
        answer = keeper.ask(Past(NOON + timedelta(seconds=n), "research-bot", request))
        assert answer.verdict is live.decision, (n, request, live.reasons, answer.reasons)
        new = await pool.fetchval("SELECT count(*) FROM questions") > questions
        assert answer.asked == new
        if new:
            waiting[n + 5] = (live.decision_id, request.payee == shops[0])
        seen.add((task, live.decision, new))
    assert len(seen) > 6, "the test must see many different cases"
