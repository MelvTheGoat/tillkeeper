"""Forecasts from the ledger. Nothing here changes any data."""

import asyncio
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from tillkeeper.contracts import BudgetForecast, Policy, SpendForecast, SpendRange
from tillkeeper.risk.forecast import DAY, MONTH, Forecast, Hours, Range, make_forecast
from tillkeeper.service import budget
from tillkeeper.service.checks import load_policy
from tillkeeper.service.db import Connection, Pool

HOUR = timedelta(hours=1)
LOOK_BACK_DAYS = 90
"""Older spending says little about tomorrow."""
_HOURS = """
SELECT family, greatest(0, floor(extract(epoch FROM $3 - spent_at) / 3600))::int AS ago,
       sum(amount)::float8 AS spent
FROM ledger WHERE owner = $1 AND state = 'spent' AND spent_at > $2 AND spent_at <= $4
GROUP BY 1, 2
UNION ALL
SELECT family, 0, sum(amount)::float8 FROM ledger
WHERE owner = $1 AND state = 'held' AND settle_by <= $4 GROUP BY 1
"""


@dataclass(frozen=True, slots=True)
class Past:
    """The money that one owner's agents spent in each hour. The last hour ends at `until`."""

    until: datetime
    agents: dict[str, list[float]]
    """Every agent together with its sub-agents."""
    everyone: list[float]

    def since_first(self, agent: str | None) -> list[float]:
        """Return the hours from the first payment on, for one agent or for all together."""
        hours = self.everyone if agent is None else self.agents.get(agent, [])
        first = next((at for at, spent in enumerate(hours) if spent), len(hours))
        return hours[first:]

    def others(self, family: Sequence[str]) -> list[Hours]:
        """Return the pasts of agents that share no budget with these."""
        return [self.since_first(name) for name in self.agents if name not in family]


async def read_past(
    connection: Connection, owner: str, until: datetime, *, days: int, ahead: timedelta = HOUR
) -> Past:
    """Read the money spent in each hour before a point in time.

    A payment counts as spent from the last moment at which it could be made. For the newest ones
    that is a few minutes `ahead`.
    """
    size = days * DAY
    since, newest = until - timedelta(days=days), until + ahead
    rows = await connection.fetch(_HOURS, owner, since, until, newest)
    agents: dict[str, list[float]] = defaultdict(lambda: [0.0] * size)
    everyone = [0.0] * size
    for row in rows:
        for name in row["family"]:
            agents[name][size - 1 - row["ago"]] += row["spent"]
        everyone[size - 1 - row["ago"]] += row["spent"]
    return Past(until, dict(agents), everyone)


async def forecast_spending(pool: Pool, owner: str, agent: str) -> SpendForecast:
    """Say what an agent will probably spend, and when its budgets run out."""
    async with pool.acquire() as connection, connection.transaction(readonly=True):
        now: datetime = await connection.fetchval("SELECT clock_timestamp()")
        policy = await load_policy(connection, owner)
        lines = await budget.read_lines(connection, owner, agent, policy, now)
        past = await read_past(connection, owner, now, days=days_for(lines))
    # The work takes some hundredths of a second, so other requests must not wait for it.
    return await asyncio.to_thread(make_view, policy, agent, lines, past)


def days_for(lines: Sequence[budget.Line]) -> int:
    """Return how many days of the past these limits and a forecast need."""
    return max(LOOK_BACK_DAYS, *(-(-line.window // timedelta(days=1)) for line in lines))


def make_view(
    policy: Policy, agent: str, lines: Sequence[budget.Line], past: Past
) -> SpendForecast:
    """Turn the past into a forecast for one agent and for every budget that it shares."""
    seen: dict[str | None, Forecast | None] = {}

    def of(scope: str | None) -> Forecast | None:
        if scope not in seen:
            others = past.others(policy.family(scope)) if scope else []
            own = past.since_first(scope)[-LOOK_BACK_DAYS * DAY :]
            # The same answer for a whole hour, so that asking twice does not look like news.
            seed = f"{scope}/{past.until:%Y-%m-%dT%H}"
            seen[scope] = make_forecast(own, others, seed=seed)
        return seen[scope]

    main = of(agent)
    budgets = []
    for line in lines:
        ahead = of(line.agent)
        if ahead is None:
            continue
        spent = past.everyone if line.agent is None else past.agents.get(line.agent, [])
        end = ahead.run_out(spent, int(line.window.total_seconds() // 3600), float(line.limit))
        likely = None if end.likely_after is None else timedelta(hours=end.likely_after)
        budgets.append(
            BudgetForecast(
                **line.show().model_dump(),
                agent=line.agent,
                chance_next_hour=end.hour,
                chance_next_day=end.day,
                chance_next_30_days=end.month,
                likely_at=None if likely is None else past.until + likely,
            )
        )
    return SpendForecast(
        agent=agent,
        currency=policy.currency,
        made_at=past.until,
        own_days=main.own_days if main else 0,
        borrowed_days=main.borrowed_days if main else 0,
        next_hour=_show(main.spending(1)) if main else None,
        next_day=_show(main.spending(DAY)) if main else None,
        next_30_days=_show(main.spending(MONTH)) if main else None,
        budgets=tuple(budgets),
    )


def _show(found: Range) -> SpendRange:
    low, middle, high = (Decimal(f"{value:.6f}") for value in (found.low, found.middle, found.high))
    return SpendRange(low=low, middle=middle, high=high)
