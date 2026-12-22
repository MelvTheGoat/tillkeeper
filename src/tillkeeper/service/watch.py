"""Look at the spending from time to time, and warn the owner.

A warning never stops a payment. It says what we saw, in our own words, without any text from an
agent or a seller.
"""

import asyncio
import logging
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from tillkeeper.contracts import OwnerWarning, Policy, SpendForecast, WarningKind
from tillkeeper.contracts.types import show_money
from tillkeeper.risk.drain import LAG, WINDOW, Drain, find_drains
from tillkeeper.risk.forecast import DAY
from tillkeeper.service import budget
from tillkeeper.service.checks import load_policy
from tillkeeper.service.db import Connection, Pool, log_event
from tillkeeper.service.metrics import ran
from tillkeeper.service.spending import Past, days_for, make_view, read_past
from tillkeeper.service.webhooks import announce

log = logging.getLogger("tillkeeper")

BETWEEN_LOOKS = timedelta(hours=1)
ACTIVE = timedelta(days=7)
"""Agents that spent nothing for this long are left alone."""
LATE = 2
"""Report a drain that was found up to this many days ago, in case the worker was off."""
_GREW_MOST = """
SELECT payee, now_a_day, before_a_day FROM (
    SELECT d.request ->> 'payee' AS payee,
           coalesce(sum(l.amount) FILTER (WHERE l.spent_at >= $3), 0)::float8
               / extract(epoch FROM $4::timestamptz - $3) * 86400 AS now_a_day,
           coalesce(sum(l.amount) FILTER (WHERE l.spent_at < $3), 0)::float8
               / extract(epoch FROM $3 - $5::timestamptz) * 86400 AS before_a_day
    FROM ledger l JOIN decisions d USING (decision_id)
    WHERE l.owner = $1 AND l.state = 'spent' AND $2 = ANY (l.family)
        AND l.spent_at >= $5 AND l.spent_at < $4
    GROUP BY 1
) p ORDER BY now_a_day - before_a_day DESC LIMIT 1
"""


@dataclass(frozen=True, slots=True)
class Found:
    """A warning before it is saved."""

    kind: WarningKind
    subject: str
    """The same subject is reported only once."""
    agent: str | None
    text: str
    data: dict[str, Any]


async def keep_watching(pool: Pool) -> None:
    """Look at every active owner, again and again."""
    while True:
        try:
            count = await look_at_everyone(pool)
            if count:
                log.info("made %d warnings", count)
            ran("warnings")
        except Exception:
            log.exception("could not look at the spending, trying again later")
        await asyncio.sleep(BETWEEN_LOOKS.total_seconds())


async def look_at_everyone(pool: Pool) -> int:
    """Look at every owner whose agents spent something. Returns the number of new warnings."""
    owners = await pool.fetch(
        "SELECT owner FROM owners o WHERE EXISTS (SELECT 1 FROM ledger l WHERE l.owner = o.owner"
        " AND l.state = 'spent' AND l.spent_at > clock_timestamp() - $1::interval)",
        ACTIVE,
    )
    return sum([await look_at(pool, row["owner"]) for row in owners])


async def look_at(pool: Pool, owner: str) -> int:
    """Look at one owner's agents. Returns the number of new warnings."""
    async with pool.acquire() as connection:
        now: datetime = await connection.fetchval("SELECT clock_timestamp()")
        policy = await load_policy(connection, owner)
        found = await _budgets(connection, owner, policy, now)
        if policy.warnings.slow_drain_days:
            found += await _drains(connection, owner, policy, now)
        return sum([await _save(connection, owner, one, now) for one in found])


async def _budgets(
    connection: Connection, owner: str, policy: Policy, now: datetime
) -> list[Found]:
    past = await read_past(connection, owner, now, days=1)
    names = [name for name, hours in past.agents.items() if any(hours)]
    lines = {n: await budget.read_lines(connection, owner, n, policy, now) for n in names}
    if not lines:
        return []
    days = max(days_for(some) for some in lines.values())
    past = await read_past(connection, owner, now, days=days)
    found: dict[str, Found] = {}
    for name, some in lines.items():
        view = await asyncio.to_thread(make_view, policy, name, some, past)
        found |= {one.subject: one for one in _budget_warnings(view, policy, now)}
    return list(found.values())


def _budget_warnings(view: SpendForecast, policy: Policy, now: datetime) -> Iterator[Found]:
    for line in view.budgets:
        if line.chance_next_day < policy.warnings.budget_chance:
            continue
        name = line.agent or "All agents together"
        limit = f"{show_money(line.limit)} {policy.currency} for {line.window_hours} hours"
        used_up = line.left <= 0
        when = f" It may be around {line.likely_at:%d %B, %H:%M} UTC." if line.likely_at else ""
        yield Found(
            WarningKind.BUDGET,
            f"{line.agent or ''}/{line.window_hours}/{now:%Y-%m-%d}",
            line.agent,
            f"{name}: the budget of {limit} is used up."
            if used_up
            else f"{name}: the budget of {limit} will probably run out in the next 24 hours. The"
            f" chance is {line.chance_next_day * 100:.0f}%.{when}",
            line.model_dump(mode="json"),
        )


async def _drains(connection: Connection, owner: str, policy: Policy, now: datetime) -> list[Found]:
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    whole = LAG + WINDOW + 60
    past = await read_past(connection, owner, midnight, days=whole, ahead=timedelta(0))
    found = []
    for agent in past.agents:
        days = _whole_days(past, agent)
        first = midnight.toordinal() - len(days)
        limit, name = policy.warnings.slow_drain_days, f"{owner}/{agent}"
        for drain in find_drains(days, limit, name=name, first=first):
            if drain.day < len(days) - 1 - LATE:
                continue
            ago = timedelta(days=len(days) - drain.since)
            since, until = midnight - ago, midnight - timedelta(days=len(days) - 1 - drain.day)
            grew: str | None = await connection.fetchval(
                _GREW_MOST, owner, agent, since, until, since - timedelta(days=WINDOW)
            )
            found.append(_drain_warning(agent, drain, policy, since, until, grew))
    return found


def _whole_days(past: Past, agent: str) -> list[float]:
    hours = past.since_first(agent)
    hours = [0.0] * (-len(hours) % DAY) + hours
    return [sum(hours[at : at + DAY]) for at in range(0, len(hours), DAY)]


def _drain_warning(
    agent: str,
    drain: Drain,
    policy: Policy,
    since: datetime,
    until: datetime,
    grew_most: str | None,
) -> Found:
    def money(amount: float) -> str:
        return f"{show_money(Decimal(f'{amount:.4g}'))} {policy.currency}"

    return Found(
        WarningKind.SLOW_DRAIN,
        f"{agent}/{until:%Y-%m-%d}",
        agent,
        f"{agent} has been spending more than usual since about {since:%d %B}: {money(drain.now)} a"
        f" day, and before that {money(drain.usual)}. That is {money(drain.extra)} extra so far."
        " It may be a slow theft, or simply more work.",
        {
            "since": since.isoformat(),
            "usual_a_day": drain.usual,
            "now_a_day": drain.now,
            "extra": drain.extra,
            "payee_that_grew_most": grew_most,
        },
    )


async def _save(connection: Connection, owner: str, found: Found, now: datetime) -> int:
    warning_id = f"warn_{secrets.token_hex(12)}"
    async with connection.transaction():
        saved = await connection.fetchval(
            "INSERT INTO warnings (warning_id, owner, kind, subject, agent, text, data, at)"
            " VALUES ($1, $2, $3, $4, $5, $6, $7, $8) ON CONFLICT DO NOTHING RETURNING warning_id",
            warning_id,
            owner,
            found.kind.value,
            found.subject,
            found.agent,
            found.text,
            found.data,
            now,
        )
        if saved is None:
            return 0
        data = {"warning_id": warning_id, "kind": found.kind.value, "text": found.text}
        await log_event(connection, at=now, owner=owner, kind="warning", actor="clock", data=data)
        warning = OwnerWarning(
            warning_id=warning_id,
            kind=found.kind,
            agent=found.agent,
            text=found.text,
            data=found.data,
            at=now,
        )
        await announce(connection, owner, "warning.added", warning.model_dump(mode="json"), now)
    return 1


async def list_warnings(pool: Pool, owner: str, days: int) -> list[OwnerWarning]:
    """List the warnings of the last days, the newest first."""
    rows = await pool.fetch(
        "SELECT warning_id, kind, agent, text, data, at FROM warnings WHERE owner = $1"
        " AND at > clock_timestamp() - $2::interval ORDER BY at DESC, warning_id LIMIT 500",
        owner,
        timedelta(days=days),
    )
    return [OwnerWarning.model_validate(dict(row)) for row in rows]
