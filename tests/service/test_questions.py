"""Questions to a person in the live service: who is asked, once, and what the answer does."""

import asyncio
from collections.abc import Callable
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tests.risk.test_model import simple_model
from tests.service.conftest import AGENT, PERSON, POLICY, TimeMachine
from tillkeeper.contracts import (
    Decision,
    ErrorCode,
    NextAction,
    PaymentRequest,
    ReasonCode,
    TillkeeperError,
    Verdict,
)
from tillkeeper.risk.explain import Covers
from tillkeeper.risk.model import read_model
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.owner import OwnerActions

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]
KNOWN, STRANGE = "0x" + "c1" * 20, "0x" + "c2" * 20


@pytest.fixture
async def judged(pool: Pool, token_key: Ed25519PrivateKey, pay: Pay) -> Checks:
    """A service whose model asks a person when a known site sends another payee."""
    model = read_model(simple_model(scale=[[0.0, -6.0], [1.0, 0.0], [2.0, 2.0]]))
    checks = Checks(pool, token_key, model)
    await checks.check(AGENT, pay(0.02, payee=KNOWN))
    return checks


async def test_many_payments_wait_for_one_answer(
    judged: Checks, owner: OwnerActions, pay: Pay
) -> None:
    held = [await judged.check(AGENT, pay(0.02, payee=STRANGE)) for _ in range(5)]
    assert {d.decision for d in held} == {Verdict.HOLD}
    [shown] = await owner.holds(PERSON)
    assert (shown.covers, shown.waiting) == (Covers.PAYEE, 5)
    assert shown.decision.decision_id == held[0].decision_id, "the person sees the first one"
    assert "24 hours" in shown.if_yes
    assert "cannot pay this payee" in shown.if_no
    assert shown.if_no_answer == "Nothing is paid."


async def test_a_yes_lets_the_others_and_later_ones_through(
    judged: Checks, owner: OwnerActions, pay: Pay
) -> None:
    first, second = [await judged.check(AGENT, pay(0.02, payee=STRANGE)) for _ in range(2)]
    approved = await judged.answer(PERSON, first.decision_id, approve=True)
    assert approved.decision is Verdict.ALLOW
    assert approved.reasons[0].code is ReasonCode.APPROVED_BY_PERSON
    assert await owner.holds(PERSON) == []
    collected = await judged.get("acme", "research-bot", second.decision_id)
    assert collected.decision is Verdict.ALLOW
    assert collected.approval_token
    assert collected.reasons[0].code is ReasonCode.CLEARED_BY_PERSON
    later = await judged.check(AGENT, pay(0.01, payee=STRANGE, resource="https://other.example"))
    assert later.decision is Verdict.ALLOW


async def test_a_yes_does_not_reach_a_larger_payment(judged: Checks, pay: Pay) -> None:
    """Otherwise a seller could start small, and take a lot once a person said yes."""
    small = await judged.check(AGENT, pay(0.02, payee=STRANGE))
    large = await judged.check(AGENT, pay(0.4, payee=STRANGE, quoted_amount=100_000))
    await judged.answer(PERSON, small.decision_id, approve=True)
    dear = await judged.check(AGENT, pay(0.02, payee=STRANGE, quoted_amount=5_000))
    assert dear.decision is Verdict.ALLOW
    still = await judged.get("acme", "research-bot", large.decision_id)
    assert still.decision is Verdict.HOLD, "it now has its own question"
    assert (await judged.answer(PERSON, large.decision_id, approve=True)).approval_token


async def test_a_no_closes_the_others_and_blocks_the_payee(
    judged: Checks, pay: Pay, pool: Pool, time_passes: TimeMachine
) -> None:
    first, second = [await judged.check(AGENT, pay(0.02, payee=STRANGE)) for _ in range(2)]
    refused = await judged.answer(PERSON, first.decision_id, approve=False)
    assert refused.decision is Verdict.BLOCK
    assert await judged.close_late_holds() == 1, "the agent never came back for the second"
    other = await judged.get("acme", "research-bot", second.decision_id)
    assert [r.code for r in other.reasons] == [ReasonCode.REFUSED_BY_PERSON]
    again = await judged.check(AGENT, pay(0.01, payee=STRANGE))
    assert (again.decision, again.reasons[0].code) == (Verdict.BLOCK, ReasonCode.PAYEE_REFUSED)
    await time_passes(timedelta(hours=25))
    fresh = await judged.check(AGENT, pay(0.01, payee=STRANGE))
    assert fresh.decision is Verdict.HOLD, "after a day we ask again"
    assert await pool.fetchval("SELECT count(*) FROM events WHERE kind = 'hold_answered'") == 2


async def test_only_one_answer_counts(judged: Checks, pay: Pay) -> None:
    first, second = [await judged.check(AGENT, pay(0.02, payee=STRANGE)) for _ in range(2)]

    async def say(decision: Decision, approve: bool) -> str:
        try:
            await judged.answer(PERSON, decision.decision_id, approve=approve)
        except TillkeeperError as error:
            return error.code
        return "counted"

    said = await asyncio.gather(say(first, True), say(second, False), say(first, False))
    assert sorted(said) == [ErrorCode.ALREADY_ANSWERED, ErrorCode.ALREADY_ANSWERED, "counted"]


async def test_an_approved_payment_that_nobody_collects_is_closed(
    judged: Checks, pay: Pay, time_passes: TimeMachine
) -> None:
    first, second = [await judged.check(AGENT, pay(0.02, payee=STRANGE)) for _ in range(2)]
    await judged.answer(PERSON, first.decision_id, approve=True)
    await time_passes(timedelta(minutes=6))
    assert await judged.close_late_holds() == 1
    closed = await judged.get("acme", "research-bot", second.decision_id)
    assert (closed.decision, closed.reasons[0].code) == (Verdict.BLOCK, ReasonCode.NOT_COLLECTED)


async def test_no_answer_means_no_payment_and_no_opinion(
    judged: Checks, pay: Pay, time_passes: TimeMachine
) -> None:
    held = await judged.check(AGENT, pay(0.02, payee=STRANGE))
    await time_passes(timedelta(minutes=61))
    closed = await judged.get("acme", "research-bot", held.decision_id)
    assert (closed.decision, closed.reasons[0].code) == (Verdict.BLOCK, ReasonCode.NO_ANSWER)
    with pytest.raises(TillkeeperError, match="already_answered"):
        await judged.answer(PERSON, held.decision_id, approve=True)
    assert (await judged.check(AGENT, pay(0.02, payee=STRANGE))).decision is Verdict.HOLD


async def test_an_owners_own_limit_asks_for_each_payment(
    judged: Checks, owner: OwnerActions, pay: Pay
) -> None:
    """The owner wants to see every payment above 50 cents. A yes to one is no yes to the next."""
    first = await judged.check(AGENT, pay(0.6, payee=KNOWN))
    second = await judged.check(AGENT, pay(0.6, payee=KNOWN))
    assert {h.covers for h in await owner.holds(PERSON)} == {Covers.PAYMENT}
    assert len(await owner.holds(PERSON)) == 2
    assert (await judged.answer(PERSON, first.decision_id, approve=True)).approval_token
    assert (await judged.get("acme", None, second.decision_id)).decision is Verdict.HOLD


async def test_a_yes_never_changes_an_exact_rule(
    judged: Checks, owner: OwnerActions, pay: Pay
) -> None:
    held = await judged.check(AGENT, pay(0.02, payee=STRANGE))
    text = POLICY.replace('blocked = ["', f'blocked = ["{STRANGE}", "')
    await owner.set_policy(PERSON, text)
    answered = await judged.answer(PERSON, held.decision_id, approve=True)
    assert (answered.decision, answered.reasons[0].code) == (
        Verdict.BLOCK,
        ReasonCode.PAYEE_BLOCKED,
    )


async def test_if_the_price_expired_while_we_waited_the_agent_gets_a_new_one(
    judged: Checks, pay: Pay, pool: Pool
) -> None:
    now = await pool.fetchval("SELECT clock_timestamp()")
    request = pay(0.6, payee=KNOWN, expires_at=(now + timedelta(milliseconds=300)).isoformat())
    held = await judged.check(AGENT, request)
    assert held.decision is Verdict.HOLD
    await asyncio.sleep(0.4)
    approved = await judged.answer(PERSON, held.decision_id, approve=True)
    assert approved.decision is Verdict.ALLOW
    assert approved.next_step.action is NextAction.GET_NEW_QUOTE
    assert approved.next_step.max_amount == 600_000
    late = await judged.check(AGENT, pay(0.02, expires_at=now.isoformat()))
    assert late.decision is Verdict.BLOCK, "nobody said yes to this one"
