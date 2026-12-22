"""Look at the database from time to time, and turn what it says into numbers for the dashboards.

The worker does this once a minute, and the heavier parts once an hour. A check never waits for it.
"""

import asyncio
import logging
import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta

import httpx
from prometheus_client import Gauge
from redis.asyncio import Redis
from redis.exceptions import RedisError

from tillkeeper.risk.drift import drift
from tillkeeper.risk.features import NAMES
from tillkeeper.risk.model import load_model
from tillkeeper.service.config import Settings
from tillkeeper.service.db import Connection, Pool
from tillkeeper.service.lessons import FEATURES_ID, unpack
from tillkeeper.service.metrics import ran
from tillkeeper.service.models import live_version
from tillkeeper.service.reviews import what_people_said

log = logging.getLogger("tillkeeper")

PAUSE = 60
HEAVY_PARTS_EVERY = 60
"""One in this many rounds also does the heavier parts."""
DAY, USUAL, MONTH = timedelta(days=1), timedelta(days=28), timedelta(days=30)
SAMPLE = 5000
"""How many payments we compare on each side to see drift."""


def _gauge(name: str, says: str, *labels: str) -> Gauge:
    return Gauge(f"tillkeeper_{name}", says, labels)


PAYMENTS = _gauge("payments_last_day", "Payments in the last 24 hours, by answer", "answer")
MONEY = _gauge(
    "money_last_day", "Money in the last 24 hours, by what became of it", "currency", "state"
)
HELD_LATE = _gauge("unsettled_seconds", "How late the oldest unsettled payment is")
WAITING = _gauge("questions_waiting", "Questions that wait for a person")
QUESTIONS = _gauge("questions_last_day", "Questions closed in the last 24 hours", "answer")
SANCTIONS_AGE = _gauge("sanctions_list_age_seconds", "Time since we last looked for a newer list")
WEBHOOK_LATE = _gauge("webhook_waiting_seconds", "How long the oldest unsent message waits")
LIVE_MODEL = _gauge("live_model", "Is 1 for the risk model that decides", "version")
CHANCE = _gauge("model_chance", "Average chance of a loss in the last 24 hours")
SILENT = _gauge("silent_model_stops", "Share of payments that the silent model would stop", "model")
DRIFT = _gauge("drift", "How much each number of the model changed against four weeks", "number")
REVIEWED = _gauge("reviews", "Answers in 30 days about payments picked by chance", "answer")
WRONG_SHARE = _gauge("wrong_share", "Estimated share of paid payments that were wrong")
FORECASTS = _gauge("forecasts", "Day forecasts in 7 days whose day is over")
FORECAST_INSIDE = _gauge("forecast_inside", "Share of them where spending was inside the range")
FORECAST_ERROR = _gauge("forecast_error", "Size of their errors, as a share of the spending")
REACHABLE = _gauge("reachable", "Is 1 if the worker can reach it", "what")
DATABASE_SIZE = _gauge("database_bytes", "Size of the database")
PRICE = _gauge("usd_per_hour", "What this installation costs in an hour, as the operator says")


async def keep_looking(pool: Pool, settings: Settings) -> None:
    """Look again and again."""
    PRICE.set(settings.usd_per_hour if settings.usd_per_hour is not None else math.nan)
    redis: Redis = Redis.from_url(settings.redis_url, socket_timeout=2)
    turn = 0
    async with httpx.AsyncClient(timeout=5) as http:
        while True:
            try:
                await look(pool)
                if turn % HEAVY_PARTS_EVERY == 0:
                    await look_closely(pool)
                await _reach(http, redis, settings)
                ran("state")
                turn += 1
            except Exception:
                log.exception("could not work out the numbers for the dashboards")
            await asyncio.sleep(PAUSE)


async def look(pool: Pool) -> None:
    """Set the numbers that are cheap to work out."""
    async with pool.acquire() as connection, connection.transaction(readonly=True):
        now: datetime = await connection.fetchval("SELECT clock_timestamp()")
        await _money(connection, now)
        await _questions(connection, now)
        await _model(connection, now)
        row = await connection.fetchrow(
            """
            SELECT (SELECT extract(epoch FROM $1 - min(settle_by)) FROM ledger
                        WHERE state = 'held' AND settle_by < $1)::float8 AS unsettled,
                   (SELECT extract(epoch FROM $1 - checked_at) FROM sanctions_list)::float8 AS list,
                   (SELECT extract(epoch FROM $1 - min(at)) FROM webhook_messages
                        WHERE next_try_at IS NOT NULL)::float8 AS webhook,
                   pg_database_size(current_database()) AS size
            """,
            now,
        )
    if row is not None:
        HELD_LATE.set(row["unsettled"] or 0)
        SANCTIONS_AGE.set(math.inf if row["list"] is None else max(0, row["list"]))
        WEBHOOK_LATE.set(row["webhook"] or 0)
        DATABASE_SIZE.set(row["size"])


async def look_closely(pool: Pool) -> None:
    """Set the numbers that take longer."""
    async with pool.acquire() as connection, connection.transaction(readonly=True):
        now: datetime = await connection.fetchval("SELECT clock_timestamp()")
        await _reviews(connection, now)
        await _forecasts(connection, now)
        before = await _numbers(connection, now - USUAL, now - DAY)
        today = await _numbers(connection, now - DAY, now)
    changed = await asyncio.to_thread(_drifts, before, today)
    _replace(DRIFT, {(name,): value for name, value in changed.items()})


def _replace(gauge: Gauge, values: Mapping[tuple[str, ...], float]) -> None:
    """Set all values of a gauge, and drop the ones that are gone."""
    gauge.clear()
    for labels, value in values.items():
        gauge.labels(*labels).set(value)


async def _money(connection: Connection, now: datetime) -> None:
    rows = await connection.fetch(
        "SELECT verdict, count(*) AS count FROM decisions WHERE decided_at > $1 GROUP BY 1",
        now - DAY,
    )
    counts = {"allow": 0, "hold": 0, "block": 0} | {r["verdict"]: r["count"] for r in rows}
    _replace(PAYMENTS, {(answer,): size for answer, size in counts.items()})
    rows = await connection.fetch(
        """
        SELECT d.answer ->> 'currency' AS currency, 'spent' AS state, sum(l.amount)::float8 AS sum
        FROM ledger l JOIN decisions d USING (decision_id)
        WHERE l.state = 'spent' AND l.spent_at > $1 GROUP BY 1
        UNION ALL
        SELECT d.answer ->> 'currency', 'set_aside', sum(l.amount)::float8
        FROM ledger l JOIN decisions d USING (decision_id) WHERE l.state = 'held' GROUP BY 1
        UNION ALL
        SELECT d.answer ->> 'currency',
               CASE d.verdict WHEN 'hold' THEN 'waiting' ELSE 'stopped' END, sum(s.amount)
        FROM decisions d JOIN seen s USING (decision_id)
        WHERE d.verdict <> 'allow' AND d.decided_at > $1 GROUP BY 1, 2
        """,
        now - DAY,
    )
    _replace(MONEY, {(row["currency"], row["state"]): row["sum"] for row in rows})


async def _questions(connection: Connection, now: datetime) -> None:
    WAITING.set(
        await connection.fetchval(
            "SELECT count(*) FROM questions WHERE state = 'open' AND until > $1", now
        )
    )
    rows = await connection.fetch(
        "SELECT state, count(*) AS count FROM questions"
        " WHERE opened_at > $1 AND state <> 'open' GROUP BY 1",
        now - DAY,
    )
    counts = {"approved": 0, "refused": 0, "unanswered": 0} | {r["state"]: r["count"] for r in rows}
    _replace(QUESTIONS, {(answer,): size for answer, size in counts.items()})


async def _model(connection: Connection, now: datetime) -> None:
    version = await live_version(connection) or load_model().version
    _replace(LIVE_MODEL, {(version,): 1})
    chance = await connection.fetchval("SELECT avg(chance) FROM seen WHERE at > $1", now - DAY)
    CHANCE.set(math.nan if chance is None else chance)
    row = await connection.fetchrow(
        "SELECT avg((answer <> 'allow')::int)::float8 AS new,"
        " avg((live_answer <> 'allow')::int)::float8 AS live"
        " FROM silent_answers JOIN models USING (version) WHERE state = 'silent'"
    )
    shares = {} if row is None or row["new"] is None else dict(row)
    _replace(SILENT, {(which,): share for which, share in shares.items()})


async def _reviews(connection: Connection, now: datetime) -> None:
    said = await what_people_said(connection, now - MONTH)
    _replace(REVIEWED, {("fine",): said.answers - said.wrong, ("wrong",): said.wrong})
    WRONG_SHARE.set(math.nan if said.share_wrong is None else said.share_wrong)


async def _forecasts(connection: Connection, now: datetime) -> None:
    row = await connection.fetchrow(
        "SELECT count(*) AS days, avg((spent BETWEEN low AND high)::int)::float8 AS inside,"
        " sum(abs(spent - middle)) / nullif(sum(spent), 0) AS error"
        " FROM forecast_checks WHERE spent IS NOT NULL AND made_at > $1",
        now - timedelta(days=8),
    )
    days, inside, error = row or (0, None, None)
    FORECASTS.set(days)
    FORECAST_INSIDE.set(math.nan if inside is None else inside)
    FORECAST_ERROR.set(math.nan if error is None else error)


async def _numbers(connection: Connection, since: datetime, until: datetime) -> list[bytes]:
    rows = await connection.fetch(
        "SELECT numbers FROM seen WHERE at > $1 AND at <= $2 AND features = $3"
        " ORDER BY random() LIMIT $4",
        since,
        until,
        FEATURES_ID,
        SAMPLE,
    )
    return [row["numbers"] for row in rows]


def _drifts(before: Sequence[bytes], now: Sequence[bytes]) -> dict[str, float]:
    old, new = (_columns(rows) for rows in (before, now))
    found = {name: drift(old.get(name, ()), new.get(name, ())) for name in NAMES}
    return {name: value for name, value in found.items() if value is not None}


def _columns(rows: Iterable[bytes]) -> dict[str, tuple[float, ...]]:
    seen = [unpack(row)[0] for row in rows]
    return dict(zip(NAMES, zip(*seen, strict=True), strict=True)) if seen else {}


async def _reach(http: httpx.AsyncClient, redis: Redis, settings: Settings) -> None:
    """See if the other parts answer."""

    async def is_there(url: str) -> bool:
        try:
            return (await http.get(url)).is_success
        except httpx.HTTPError:
            return False

    found = {}
    try:
        found["redis"] = bool(await redis.ping())
    except (RedisError, OSError):
        found["redis"] = False
    signers = {s.url for s in (settings.signer, *settings.signers.values()) if s}
    if signers:
        found["signer"] = all([await is_there(f"{url.rstrip('/')}/health") for url in signers])
    _replace(REACHABLE, {(what,): float(up) for what, up in found.items()})
