"""Budgets must hold when many payments arrive at once, and over any stretch of time."""

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tests.service.conftest import AGENT, HELPER, PERSON, POLICY, TimeMachine
from tillkeeper.contracts import PaymentRequest, ReasonCode, Verdict, read_policy
from tillkeeper.service import budget
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.owner import OwnerActions, read_budget
from tillkeeper.service.settle import Settler

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]


async def test_many_payments_at_once_cannot_pass_the_limit(
    checks: Checks, pay: Pay, pool: Pool
) -> None:
    decisions = await asyncio.gather(*(checks.check(AGENT, pay(0.4)) for _ in range(40)))
    allowed = [d for d in decisions if d.decision is Verdict.ALLOW]
    assert len(allowed) == 7, "seven payments of 0.40 fit in 3.00, and eight do not"
    assert await pool.fetchval("SELECT sum(amount) FROM ledger") == Decimal("2.8")


async def test_the_same_retry_many_times_at_once_pays_once(
    checks: Checks, pay: Pay, pool: Pool
) -> None:
    request = pay(0.4)
    decisions = await asyncio.gather(*(checks.check(AGENT, request) for _ in range(20)))
    assert len({d.approval_token for d in decisions}) == 1
    assert await pool.fetchval("SELECT count(*) FROM ledger") == 1


async def test_sub_agents_share_their_parents_budget(checks: Checks, pay: Pay) -> None:
    def ask(turn: int) -> asyncio.Task[object]:
        helper = turn % 2 == 0
        request = pay(0.4, agent="search-helper" if helper else "research-bot")
        return asyncio.ensure_future(checks.check(HELPER if helper else AGENT, request))

    decisions = await asyncio.gather(*(ask(i) for i in range(30)))
    assert sum(d.decision is Verdict.ALLOW for d in decisions) == 7  # type: ignore[attr-defined]


async def test_midnight_does_not_reset_a_budget(
    checks: Checks, pay: Pay, pool: Pool, time_passes: TimeMachine
) -> None:
    """Spend the hour's budget, then move forward a little at a time."""
    for _ in range(3):
        assert (await checks.check(AGENT, pay(1.0, note=None))).decision is Verdict.HOLD
    for _ in range(6):
        assert (await checks.check(AGENT, pay(0.5))).decision is Verdict.ALLOW
    await time_passes(timedelta(minutes=30))
    assert await Settler(pool, None, None).run_once() == 6
    refused = await checks.check(AGENT, pay(0.01))
    assert refused.reasons[0].code is ReasonCode.OVER_BUDGET
    await time_passes(timedelta(minutes=37))
    assert (await checks.check(AGENT, pay(0.5))).decision is Verdict.ALLOW


async def test_money_set_aside_never_gets_too_old_to_count(
    checks: Checks, pay: Pay, time_passes: TimeMachine
) -> None:
    for _ in range(6):
        await checks.check(AGENT, pay(0.5))
    await time_passes(timedelta(days=30))
    assert (await checks.check(AGENT, pay(0.01))).decision is Verdict.BLOCK


async def test_lowering_a_limit_never_shows_a_budget_below_zero(
    checks: Checks, owner: OwnerActions, pay: Pay, pool: Pool
) -> None:
    for _ in range(5):
        await checks.check(AGENT, pay(0.5))
    await owner.set_policy(PERSON, POLICY.replace('amount = "3.00"', 'amount = "1.00"'))
    view = await read_budget(pool, "acme", "research-bot")
    assert [line.left for line in view.lines] == [Decimal(0), Decimal("7.5")]


async def test_the_most_it_could_lose_in_a_day(checks: Checks, pay: Pay, pool: Pool) -> None:
    """The agent may spend 3.00 an hour, but the owner's 10.00 a day is tighter."""
    view = await read_budget(pool, "acme", "research-bot")
    assert view.most_it_could_lose_in_24_hours == Decimal(10)
    await checks.check(AGENT, pay(0.5))
    view = await read_budget(pool, "acme", "research-bot")
    assert view.most_it_could_lose_in_24_hours == Decimal(10), "money set aside can still be lost"


STEP = st.tuples(st.integers(0, 40), st.integers(1, 100), st.sampled_from(["spent", "released"]))


@given(steps=st.lists(STEP, min_size=5, max_size=25))
@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
async def test_no_stretch_of_time_ever_goes_over(
    tables_owner: Pool, steps: list[tuple[int, int, str]]
) -> None:
    """Try random payments at random times, settled at the last possible moment.

    Then look at every stretch of one hour and check what was really spent in it.
    """
    policy = read_policy(POLICY.replace('"10.00"', '"9999"').replace('"1.00"', '"999"'))
    limit = Decimal("3.00")
    now = datetime.fromisoformat("2026-12-21T00:00:00+00:00")
    spent: list[tuple[datetime, Decimal]] = []
    async with tables_owner.acquire() as connection, connection.transaction():
        await connection.execute(
            "ALTER TABLE ledger DROP CONSTRAINT IF EXISTS ledger_decision_id_fkey"
        )
        await connection.execute("DELETE FROM ledger")
        waiting: list[tuple[datetime, str, Decimal, str]] = []
        for number, (minutes, cents, end) in enumerate(steps):
            now += timedelta(minutes=minutes)
            for entry in [w for w in waiting if w[0] <= now]:
                waiting.remove(entry)
                settle_by, name, amount, how = entry
                if how == "spent":
                    await budget.mark_spent(connection, name)
                    spent.append((settle_by, amount))
                else:
                    await budget.release(connection, name)
            amount = Decimal(cents) / 50
            lines = await budget.read_lines(connection, "acme", "research-bot", policy, now)
            if any(amount > line.left for line in lines):
                continue
            settle_by = now + timedelta(minutes=6)
            await budget.reserve(
                connection,
                decision_id=str(number),
                owner="acme",
                family=["research-bot"],
                amount=amount,
                token_id=str(number),
                token_issued_at=now,
                token_expires_at=now + timedelta(minutes=1),
                settle_by=settle_by,
            )
            waiting.append((settle_by, str(number), amount, end))
    spent += [(at, amount) for at, _, amount, how in waiting if how == "spent"]
    for end_of_stretch, _ in spent:
        start = end_of_stretch - timedelta(hours=1)
        assert sum(a for at, a in spent if start < at <= end_of_stretch) <= limit
