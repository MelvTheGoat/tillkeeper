"""Forecasts, on a real database."""

from collections.abc import Callable
from decimal import Decimal

import pytest

from tests.service.conftest import AGENT, Api, spent
from tillkeeper.contracts import PaymentRequest
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.limits import FORECASTS_PER_MINUTE
from tillkeeper.service.spending import forecast_spending

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]


async def test_a_forecast_says_what_comes_and_when_a_budget_ends(pool: Pool) -> None:
    for day in range(20):
        await spent(pool, day + 0.3, 2.0 + day % 3)
    forecast = await forecast_spending(pool, "acme", "research-bot")
    assert (forecast.currency, forecast.own_days, forecast.borrowed_days) == ("USD", 19, 0)
    assert forecast.next_day is not None
    assert forecast.next_30_days is not None
    assert 1 < forecast.next_day.low <= forecast.next_day.middle <= forecast.next_day.high < 9
    assert forecast.next_30_days.middle > 10 * forecast.next_day.middle
    hourly, daily = forecast.budgets
    assert (hourly.applies_to, hourly.agent, hourly.window_hours) == ("agent", "research-bot", 1)
    assert (daily.applies_to, daily.agent, daily.window_hours) == ("owner", None, 24)
    # Every third day costs 4 dollars in one hour, and this agent may spend only 3.
    assert hourly.chance_next_30_days > 0.5 > daily.chance_next_day
    assert hourly.likely_at is not None
    assert hourly.likely_at > forecast.made_at


async def test_a_parent_answers_for_its_helpers(pool: Pool) -> None:
    for day in range(16):
        await spent(pool, day + 0.3, 2.0, "search-helper", "research-bot")
    parent = await forecast_spending(pool, "acme", "research-bot")
    helper = await forecast_spending(pool, "acme", "search-helper")
    assert parent.next_day is not None
    assert helper.next_day is not None
    assert parent.next_day.middle == pytest.approx(helper.next_day.middle, rel=Decimal("0.2"))
    assert helper.budgets[0].applies_to == "parent_agent"
    assert helper.budgets[0].agent == "research-bot"


async def test_a_new_agent_has_no_forecast_unless_it_can_borrow(pool: Pool) -> None:
    await spent(pool, 0.2, 0.5, "new-bot")
    alone = await forecast_spending(pool, "acme", "new-bot")
    assert (alone.next_day, alone.own_days, alone.budgets) == (None, 0, ())
    for day in range(10):
        await spent(pool, day + 0.3, 2.0)
    borrowed = await forecast_spending(pool, "acme", "new-bot")
    assert borrowed.next_day is not None
    assert borrowed.borrowed_days > 0


async def test_money_that_is_set_aside_counts(pool: Pool, checks: Checks, pay: Pay) -> None:
    for day in range(16):
        await spent(pool, day + 0.5, 0.1)
    before = await forecast_spending(pool, "acme", "research-bot")
    for _ in range(6):
        await checks.check(AGENT, pay(0.45))
    after = await forecast_spending(pool, "acme", "research-bot")
    assert before.budgets[0].left == 3
    assert after.budgets[0].left == Decimal("0.3")
    assert after.budgets[0].chance_next_day > before.budgets[0].chance_next_day


async def test_the_api_gives_each_caller_only_its_own(api: Api) -> None:
    mine = await api.http.get("/v1/forecast", headers=api.agent)
    assert (mine.status_code, mine.json()["agent"]) == (200, "research-bot")
    other = await api.http.get("/v1/forecast?agent=other", headers=api.agent)
    assert other.status_code == 403
    for_person = await api.http.get("/v1/forecast?agent=other", headers=api.person)
    assert for_person.json()["agent"] == "other"
    assert (await api.http.get("/v1/forecast", headers=api.person)).status_code == 422


async def test_nobody_can_slow_the_service_down_with_forecasts(api: Api) -> None:
    async def ask() -> int:
        return (await api.http.get("/v1/forecast", headers=api.agent)).status_code

    codes = [await ask() for _ in range(2 * FORECASTS_PER_MINUTE + 1)]
    assert codes[0] == 200
    assert codes[-1] == 429, "even if a new minute started in between"
