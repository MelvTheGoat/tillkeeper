"""Warnings for the owner, on a real database."""

from datetime import timedelta

import pytest

from tests.service.conftest import PERSON, Api, TimeMachine, spent
from tillkeeper.contracts import OwnerWarning, WarningKind
from tillkeeper.service.db import Pool
from tillkeeper.service.owner import OwnerActions
from tillkeeper.service.watch import list_warnings, look_at_everyone

pytestmark = pytest.mark.anyio
OTHER = "0x" + "cd" * 20


async def nearly_out_of_budget(pool: Pool) -> None:
    """9 of 10 dollars are gone, and at this time of day the agent always spends again."""
    for day in range(1, 20):
        await spent(pool, day + 0.9, 9.5, "shopping-bot")
    await spent(pool, 0.1, 9.0, "shopping-bot")


async def test_a_budget_warning_comes_once_a_day(pool: Pool) -> None:
    await nearly_out_of_budget(pool)
    assert await look_at_everyone(pool) == 1
    assert await look_at_everyone(pool) == 0, "the same warning is not repeated"
    (warning,) = await list_warnings(pool, "acme", 7)
    assert (warning.kind, warning.agent) == (WarningKind.BUDGET, None)
    assert warning.text.startswith("All agents together: the budget of 10 USD for 24 hours will")
    assert await pool.fetchval("SELECT count(*) FROM events WHERE kind = 'warning'") == 1


async def test_a_quiet_owner_gets_no_warning(pool: Pool) -> None:
    for day in range(30):
        await spent(pool, day + 0.4, 0.5 + day % 4 / 10)
    assert await look_at_everyone(pool) == 0


async def test_a_slow_drain_is_reported_with_the_payee_that_grew(
    pool: Pool, time_passes: TimeMachine
) -> None:
    for day in range(-20, 60):
        await spent(pool, day + 0.01, 0.5 + day * 7 % 5 / 10)
        if day < 0:
            await spent(pool, day + 0.02, 1.0, payee=OTHER)
    found: list[OwnerWarning] = []
    for _ in range(20):
        await time_passes(timedelta(days=1))
        await look_at_everyone(pool)
        everything = await list_warnings(pool, "acme", 7)
        found = [warning for warning in everything if warning.kind is WarningKind.SLOW_DRAIN]
        if found:
            break
    assert len(found) == 1
    assert await look_at_everyone(pool) == 0, "the same drain is not reported again"
    assert found[0].agent == "research-bot"
    assert "more than usual" in found[0].text
    assert found[0].data["payee_that_grew_most"] == OTHER
    assert found[0].data["now_a_day"] > 1.5 * found[0].data["usual_a_day"]


async def test_an_owner_can_turn_drain_warnings_off(pool: Pool, owner: OwnerActions) -> None:
    _, text = await owner.policy(PERSON)
    await owner.set_policy(PERSON, f"{text}\n[warnings]\nslow_drain_days = 0\n")
    for day in range(1, 70):
        await spent(pool, day + 0.01, 0.1 if day > 15 else 2.0)
    assert await look_at_everyone(pool) == 0


async def test_warnings_stay_with_their_owner(pool: Pool) -> None:
    await nearly_out_of_budget(pool)
    await look_at_everyone(pool)
    assert await list_warnings(pool, "acme", 7)
    assert await list_warnings(pool, "someone-else", 7) == []


async def test_a_person_can_read_the_warnings(api: Api, pool: Pool) -> None:
    await nearly_out_of_budget(pool)
    assert (await api.http.get("/v1/warnings", headers=api.person)).json() == []
    await look_at_everyone(pool)
    (warning,) = (await api.http.get("/v1/warnings", headers=api.person)).json()
    assert (warning["kind"], warning["agent"]) == ("budget", None)
