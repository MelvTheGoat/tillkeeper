"""The daily limit for payees that no person has approved, and the limit against the quote."""

import asyncio
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal

import pytest

from tests.service.conftest import AGENT, HELPER, PERSON, POLICY, TimeMachine
from tillkeeper.contracts import Decision, PaymentRequest, PolicyError, ReasonCode, Verdict
from tillkeeper.contracts.policy import read_policy
from tillkeeper.risk.explain import Covers
from tillkeeper.service.checks import Checks
from tillkeeper.service.login import AgentCaller
from tillkeeper.service.owner import OwnerActions

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]
FRIEND, STRANGER, OTHER = ("0x" + pair * 20 for pair in ("f1", "a1", "a2"))
WITH_LIMITS = POLICY.replace(
    'approval = { above = "0.50" }',
    'approval = { above = "0.50", new_payees_per_day = "0.25", times_quote = 1.5 }',
).replace("payees = { blocked", f'payees = {{ allowed = ["{FRIEND}"], blocked')


@pytest.fixture
async def careful(checks: Checks, owner: OwnerActions) -> Checks:
    """The service for an owner who uses both limits."""
    await owner.set_policy(PERSON, WITH_LIMITS)
    return checks


def codes(decision: Decision) -> list[ReasonCode]:
    return [reason.code for reason in decision.reasons]


async def test_strangers_share_a_small_daily_limit(careful: Checks, pay: Pay) -> None:
    assert (await careful.check(AGENT, pay(0.2, payee=STRANGER))).decision is Verdict.ALLOW
    assert (await careful.check(AGENT, pay(0.05, payee=OTHER))).decision is Verdict.ALLOW
    held = await careful.check(AGENT, pay(0.01, payee="0x" + "a3" * 20))
    assert held.decision is Verdict.HOLD
    assert codes(held) == [ReasonCode.NEW_PAYEES_LIMIT]
    assert "0.25 a day" in held.reasons[0].text
    friend = await careful.check(AGENT, pay(0.4, payee=FRIEND))
    assert friend.decision is Verdict.ALLOW, "this one is on the list"


async def test_all_agents_of_the_owner_share_it(careful: Checks, pay: Pay) -> None:
    await careful.check(AGENT, pay(0.2, payee=STRANGER))
    helper = pay(0.1, payee=OTHER, agent=HELPER.agent, parent_agent="research-bot")
    assert (await careful.check(HELPER, helper)).decision is Verdict.HOLD


async def test_it_holds_when_many_pay_at_once(careful: Checks, pay: Pay) -> None:
    orders = [pay(0.05, payee=f"0x{n:040x}") for n in range(20)]
    answers = await asyncio.gather(*(careful.check(AGENT, order) for order in orders))
    assert sum(a.decision is Verdict.ALLOW for a in answers) == 5


async def test_one_yes_approves_a_payee_for_good(
    careful: Checks, owner: OwnerActions, pay: Pay, time_passes: TimeMachine
) -> None:
    first, second = [await careful.check(AGENT, pay(0.3, payee=STRANGER)) for _ in range(2)]
    [shown] = await owner.holds(PERSON)
    assert (shown.covers, shown.waiting) == (Covers.NEW_PAYEE, 2)
    assert "approved for all your agents" in shown.if_yes
    assert "none of your agents" in shown.if_no
    assert (await careful.answer(PERSON, first.decision_id, approve=True)).approval_token
    collected = await careful.get("acme", "research-bot", second.decision_id)
    assert collected.decision is Verdict.ALLOW
    await time_passes(timedelta(days=9))
    assert (await careful.check(AGENT, pay(0.3, payee=STRANGER))).decision is Verdict.ALLOW
    stranger = await careful.check(AGENT, pay(0.25, payee=OTHER))
    assert stranger.decision is Verdict.ALLOW, "an approved payee uses nothing of the limit"


async def test_a_yes_does_not_cover_more_than_the_person_saw(careful: Checks, pay: Pay) -> None:
    small = await careful.check(AGENT, pay(0.26, payee=STRANGER))
    await careful.answer(PERSON, small.decision_id, approve=True)
    assert (await careful.check(AGENT, pay(0.45, payee=STRANGER))).decision is Verdict.HOLD


async def test_a_no_counts_for_a_day_and_for_every_agent(
    careful: Checks, pay: Pay, time_passes: TimeMachine
) -> None:
    held = await careful.check(AGENT, pay(0.3, payee=STRANGER))
    await careful.answer(PERSON, held.decision_id, approve=False)
    small = await careful.check(AGENT, pay(0.01, payee=STRANGER))
    assert (small.decision, codes(small)) == (Verdict.BLOCK, [ReasonCode.PAYEE_REFUSED])
    helper = AgentCaller("", "acme", "search-helper")
    asked = pay(0.01, payee=STRANGER, agent=helper.agent, parent_agent="research-bot")
    assert (await careful.check(helper, asked)).decision is Verdict.BLOCK
    await time_passes(timedelta(hours=25))
    assert (await careful.check(AGENT, pay(0.01, payee=STRANGER))).decision is Verdict.ALLOW


async def test_a_later_no_takes_back_a_yes(careful: Checks, pay: Pay) -> None:
    small = await careful.check(AGENT, pay(0.26, payee=STRANGER))
    await careful.answer(PERSON, small.decision_id, approve=True)
    large = await careful.check(AGENT, pay(0.45, payee=STRANGER))
    await careful.answer(PERSON, large.decision_id, approve=False)
    assert (await careful.check(AGENT, pay(0.01, payee=STRANGER))).decision is Verdict.BLOCK


async def test_the_limit_frees_up_after_a_day(
    careful: Checks, pay: Pay, time_passes: TimeMachine
) -> None:
    await careful.check(AGENT, pay(0.25, payee=STRANGER))
    assert (await careful.check(AGENT, pay(0.01, payee=OTHER))).decision is Verdict.HOLD
    await careful._pool.execute("UPDATE ledger SET state = 'spent', spent_at = settle_by")
    await time_passes(timedelta(hours=25))
    assert (await careful.check(AGENT, pay(0.25, payee=OTHER))).decision is Verdict.ALLOW


async def test_a_price_far_above_the_quote_needs_a_person(careful: Checks, pay: Pay) -> None:
    fair = await careful.check(AGENT, pay(0.15, payee=FRIEND, quoted_amount=100_000))
    assert fair.decision is Verdict.ALLOW
    dear = await careful.check(AGENT, pay(0.2, payee=FRIEND, quoted_amount=100_000))
    assert (dear.decision, codes(dear)) == (Verdict.HOLD, [ReasonCode.PRICE_ABOVE_QUOTE])
    assert dear.reasons[0].text == "Price is 2.0 times the quote."
    assert (await careful.answer(PERSON, dear.decision_id, approve=True)).approval_token
    free = await careful.check(AGENT, pay(0.01, payee=FRIEND, quoted_amount=0))
    assert (free.decision, codes(free)) == (Verdict.HOLD, [ReasonCode.EXPECTED_FREE])
    silent = await careful.check(AGENT, pay(0.2, payee=FRIEND))
    assert silent.decision is Verdict.ALLOW, "without a quote, this limit cannot help"


async def test_without_the_settings_nothing_changes(checks: Checks, pay: Pay) -> None:
    paid = await checks.check(AGENT, pay(0.45, payee=STRANGER, quoted_amount=1))
    assert paid.decision is Verdict.ALLOW


def test_the_settings_make_sense() -> None:
    approval = read_policy(WITH_LIMITS).approval
    assert (approval.new_payees_per_day, approval.times_quote) == (Decimal("0.25"), 1.5)
    with pytest.raises(PolicyError, match="times_quote"):
        read_policy(WITH_LIMITS.replace("times_quote = 1.5", "times_quote = 0.5"))
