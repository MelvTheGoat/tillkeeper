"""Keep one forecast a day for each busy agent, and see a day later how good it was."""

import asyncio
import logging
from datetime import datetime, timedelta

from tillkeeper.service.db import Pool
from tillkeeper.service.metrics import ran
from tillkeeper.service.spending import forecast_spending

log = logging.getLogger("tillkeeper")

PAUSE = timedelta(minutes=30)
DAY = timedelta(days=1)
UNTIL_SETTLED = timedelta(minutes=15)
"""A payment counts only after its signature ran out, so we wait a little after the day is over."""


async def keep_comparing(pool: Pool) -> None:
    """Make forecasts and compare old ones with what was spent, again and again."""
    while True:
        try:
            await compare(pool)
            await make(pool)
            ran("forecast_checks")
        except Exception:
            log.exception("could not check the forecasts, trying again later")
        await asyncio.sleep(PAUSE.total_seconds())


async def make(pool: Pool) -> int:
    """Make a forecast for every agent that spent something and has none from the last day."""
    rows = await pool.fetch(
        "SELECT DISTINCT owner, family[1] AS agent FROM ledger l"
        " WHERE state = 'spent' AND spent_at > clock_timestamp() - $1::interval AND NOT EXISTS"
        "  (SELECT 1 FROM forecast_checks f WHERE f.owner = l.owner AND f.agent = l.family[1]"
        "   AND f.made_at > clock_timestamp() - $2::interval)",
        timedelta(days=7),
        DAY,
    )
    made = 0
    for owner, agent in rows:
        view = await forecast_spending(pool, owner, agent)
        if (day := view.next_day) is None:
            continue
        await pool.execute(
            "INSERT INTO forecast_checks (owner, agent, made_at, currency, low, middle, high)"
            " VALUES ($1, $2, $3, $4, $5, $6, $7)",
            *(owner, agent, view.made_at, view.currency),
            *map(float, (day.low, day.middle, day.high)),
        )
        made += 1
    return made


async def compare(pool: Pool, *, now: datetime | None = None) -> int:
    """Write down what was spent, for every forecast whose day is over."""
    now = now or await pool.fetchval("SELECT clock_timestamp()")
    done = await pool.execute(
        "UPDATE forecast_checks f SET spent = coalesce((SELECT sum(amount)::float8 FROM ledger l"
        "  WHERE l.owner = f.owner AND f.agent = ANY (l.family) AND l.state = 'spent'"
        "  AND l.spent_at > f.made_at AND l.spent_at <= f.made_at + $2::interval), 0)"
        " WHERE spent IS NULL AND made_at < $1::timestamptz - $2::interval - $3::interval",
        now,
        DAY,
        UNTIL_SETTLED,
    )
    return int(done.split()[-1])
