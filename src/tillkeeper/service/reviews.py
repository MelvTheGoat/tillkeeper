"""Ask a person to look back at a few payments that were made.

We hear about payments that we stopped, because a person answers a question. If we learned only from
those, we would never notice what we let through. So once a day we pick a few of the payments that
were made, by chance, and a person says if they were fine. The chance is saved too. Dividing by it
gives a fair picture of all payments, however few were picked.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from tillkeeper.contracts import Decision, ErrorCode, PaymentRequest, TillkeeperError, Verdict
from tillkeeper.contracts.types import Contract, Name, Time
from tillkeeper.service import budget, risk
from tillkeeper.service.checks import load_policy
from tillkeeper.service.db import Connection, Pool, log_event
from tillkeeper.service.login import PersonCaller
from tillkeeper.service.metrics import ran

log = logging.getLogger("tillkeeper")

BETWEEN_LOOKS = timedelta(hours=1)
WAIT_FOR_LATE_ONES = timedelta(hours=1)
"""After midnight. A payment counts for the moment when its signature ran out."""
STAYS_OPEN = timedelta(days=30)
WENT_WRONG = "not_delivered"


class Review(Contract):
    """A payment that a person should look back at."""

    decision: Decision
    agent: Name
    request: dict[str, Any]
    """The task, the payee and the rest of what the agent asked for. Secrets are hidden."""
    picked_at: Time


@dataclass(frozen=True)
class LookedBack:
    """What people said about payments that were picked by chance."""

    answers: int
    wrong: int
    share_wrong: float | None
    """The share of all paid payments that were wrong, as far as these answers can tell."""


async def keep_picking(pool: Pool) -> None:
    """Pick payments from yesterday, again and again. Each day is done once for each owner."""
    while True:
        try:
            if count := await pick_from_yesterday(pool):
                log.info("picked %d payments for a look back", count)
            ran("reviews")
        except Exception:
            log.exception("could not pick payments, trying again later")
        await asyncio.sleep(BETWEEN_LOOKS.total_seconds())


async def pick_from_yesterday(pool: Pool, *, now: datetime | None = None) -> int:
    """Pick from the last whole day, for every owner that we have not done yet."""
    now = now or await pool.fetchval("SELECT clock_timestamp()")
    day = (now - WAIT_FOR_LATE_ONES).date() - timedelta(days=1)
    owners = await pool.fetch(
        "SELECT owner FROM owners WHERE NOT EXISTS"
        " (SELECT 1 FROM review_days r WHERE r.owner = owners.owner AND r.day = $1)",
        day,
    )
    return sum([await _pick(pool, row["owner"], day, now) for row in owners])


async def _pick(pool: Pool, owner: str, day: date, now: datetime) -> int:
    async with pool.acquire() as connection, connection.transaction():
        await budget.lock_owner(connection, owner)
        policy = await load_policy(connection, owner)
        payments: int = await connection.fetchval(
            "SELECT count(*) FROM ledger WHERE owner = $1 AND state = 'spent'"
            " AND spent_at >= $2::date::timestamp AT TIME ZONE 'UTC'"
            " AND spent_at < ($2::date + 1)::timestamp AT TIME ZONE 'UTC'",
            owner,
            day,
        )
        done = await connection.execute(
            "INSERT INTO review_days VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
            owner,
            day,
            payments,
        )
        wanted = policy.reviews.payments_a_week / 7
        if done == "INSERT 0 0" or not payments or not wanted:
            return 0
        # Each payment has the same chance. So on some days we pick one more, or one less.
        rows = await connection.fetch(
            "INSERT INTO reviews (decision_id, owner, picked_at, chance)"
            " SELECT decision_id, owner, $3, $4 FROM ledger"
            " WHERE owner = $1 AND state = 'spent' AND random() < $4"
            " AND spent_at >= $2::date::timestamp AT TIME ZONE 'UTC'"
            " AND spent_at < ($2::date + 1)::timestamp AT TIME ZONE 'UTC'"
            " ON CONFLICT (decision_id) DO UPDATE SET chance = excluded.chance"
            " RETURNING decision_id",
            owner,
            day,
            now,
            min(1.0, wanted / payments),
        )
    return len(rows)


async def open_reviews(pool: Pool, owner: str) -> list[Review]:
    """List the payments that wait for a look back, the newest first."""
    rows = await pool.fetch(
        "SELECT d.answer AS decision, d.agent, d.request - 'mandate' AS request, r.picked_at"
        " FROM reviews r JOIN decisions d USING (decision_id)"
        " WHERE r.owner = $1 AND r.fine IS NULL AND r.picked_at > clock_timestamp() - $2::interval"
        " ORDER BY r.picked_at DESC, decision_id LIMIT 500",
        owner,
        STAYS_OPEN,
    )
    return [Review.model_validate(dict(row)) for row in rows]


async def look_back(pool: Pool, person: PersonCaller, decision_id: str, *, fine: bool) -> None:
    """Save what a person says about a finished payment. They may choose any, and may change it.

    If a paid one was wrong, the next payment to the same payee looks riskier from now on.
    """
    async with pool.acquire() as connection, connection.transaction():
        now = await budget.lock_owner(connection, person.owner)
        row = await connection.fetchrow(
            "SELECT d.verdict, d.request, r.fine FROM decisions d LEFT JOIN reviews r"
            " USING (decision_id) WHERE decision_id = $1 AND d.owner = $2",
            decision_id,
            person.owner,
        )
        if row is None:
            raise TillkeeperError(ErrorCode.NOT_FOUND)
        if row["verdict"] == Verdict.HOLD:
            raise TillkeeperError(ErrorCode.INVALID_REQUEST, "decision_id: answer the hold first")
        await connection.execute(
            "INSERT INTO reviews (decision_id, owner, picked_at, fine, answered_by, answered_at)"
            " VALUES ($1, $2, $3, $4, $5, $3) ON CONFLICT (decision_id) DO UPDATE"
            " SET fine = excluded.fine, answered_by = excluded.answered_by,"
            " answered_at = excluded.answered_at",
            decision_id,
            person.owner,
            now,
            fine,
            person.name,
        )
        await log_event(
            connection,
            at=now,
            owner=person.owner,
            kind="looked_back",
            actor=f"person:{person.name}",
            decision_id=decision_id,
            data={"fine": fine},
        )
        if not fine and row["fine"] is not False and row["verdict"] == Verdict.ALLOW:
            request = PaymentRequest.model_validate(row["request"])
            await risk.hear(connection, request, WENT_WRONG)


async def what_people_said(connection: Connection, since: datetime) -> LookedBack:
    """Work out from the answers how many of all paid payments were wrong."""
    row = await connection.fetchrow(
        "SELECT count(*) AS answers, count(*) FILTER (WHERE NOT fine) AS wrong,"
        " sum(1 / chance) FILTER (WHERE NOT fine) / sum(1 / chance) AS share"
        " FROM reviews WHERE fine IS NOT NULL AND chance IS NOT NULL AND picked_at > $1",
        since,
    )
    if row is None or not row["answers"]:
        return LookedBack(0, 0, None)
    return LookedBack(row["answers"], row["wrong"], row["share"] or 0.0)
