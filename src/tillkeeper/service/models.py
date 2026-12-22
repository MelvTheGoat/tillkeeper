"""Try a new risk model in silence, let it take over, and go back with one command.

A new model first runs next to the live one. It sees the same numbers for each real payment, but its
answers change nothing. It may take over only if it passed its tests in training and also behaved
well here. The worker does this scoring, so that a check never has to wait for it.
"""

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from tillkeeper.contracts import Verdict
from tillkeeper.risk.decide import Costs, costs_for, weigh
from tillkeeper.risk.model import RiskModel, load_model, read_model
from tillkeeper.risk.trees import FORMAT, BadModelError
from tillkeeper.service.checks import load_policy
from tillkeeper.service.db import Connection, Pool
from tillkeeper.service.lessons import FEATURES_ID, read_lessons, unpack
from tillkeeper.service.metrics import ran

log = logging.getLogger("tillkeeper")

LOOK_FOR_CHANGES = 10
"""Seconds between two looks for another live model. A rollback reaches all servers in this time."""
AT_ONCE = 500
FULL_SILENT_RUN = timedelta(days=7)
"""A week, because weekends differ from working days."""
FEWEST_PAYMENTS = 1_000
MOST_STOPPED = 1.5
"""A new model may stop at most this many times as many payments as the live one,"""
MORE_STOPPED = 0.005
"""or this share of all payments more. The larger of the two counts."""
FEWEST_KNOWN = 20
"""With fewer payments that we know the truth about, we do not compare the losses."""


class NotReady(Exception):
    """A model may not take over. The message says why."""


@dataclass(frozen=True)
class Gate:
    """One test that a new model must pass before it takes over."""

    name: str
    passed: bool
    says: str


@dataclass(frozen=True)
class Entry:
    """One model, for the list."""

    version: str
    state: str
    made_at: datetime | None
    live: bool


def parse(file: str) -> RiskModel:
    """Read a model from text, with all checks of a file."""
    data = json.loads(file)
    if data.get("format") != FORMAT:
        raise BadModelError(f"The model is not in format {FORMAT}")
    return read_model(data)


async def add_silent(pool: Pool, file: str, report: dict[str, Any]) -> str:
    """Save a new model. From now on it runs in silence. Returns its version."""
    version = parse(file).version
    if version == load_model().version:
        raise NotReady(f"There is a model called {version} already.")
    async with pool.acquire() as connection, connection.transaction():
        # One new model at a time: the older one that still ran in silence is given up.
        await connection.execute("UPDATE models SET state = 'refused' WHERE state = 'silent'")
        done = await connection.execute(
            "INSERT INTO models VALUES ($1, $2, clock_timestamp(), $3, 'silent')"
            " ON CONFLICT DO NOTHING",
            version,
            file,
            report,
        )
        if done == "INSERT 0 0":
            raise NotReady(f"There is a model called {version} already.")
    return version


async def live_version(connection: Connection) -> str | None:
    """Return the version that decides. Empty for the model from this release."""
    version: str | None = await connection.fetchval(
        "SELECT version FROM model_changes ORDER BY change_id DESC LIMIT 1"
    )
    return version


async def load_live(connection: Connection) -> RiskModel:
    """Load the model that decides now.

    After an update of Tillkeeper, an older model may not fit any more. Then we use the one that
    comes with the release, so that there is always a model.
    """
    version = await live_version(connection)
    if version is None:
        return load_model()
    file: str = await connection.fetchval("SELECT file FROM models WHERE version = $1", version)
    try:
        return parse(file)
    except (BadModelError, ValueError, KeyError):
        log.exception("model %s does not fit, using the one from this release", version)
        return load_model()


async def keep_current(
    pool: Pool, use: Callable[[RiskModel], None], *, pause: float = LOOK_FOR_CHANGES
) -> None:
    """Use the live model, and switch as soon as another one takes over or comes back."""
    now: tuple[str | None] | None = None
    while True:
        try:
            async with pool.acquire() as connection:
                version = await live_version(connection)
                if now != (version,):
                    use(await load_live(connection))
                    now = (version,)
                    log.info("the live risk model is %s", version or load_model().version)
        except Exception:
            log.exception("could not see which model is live, keeping the last one")
        await asyncio.sleep(pause)


async def list_models(connection: Connection) -> list[Entry]:
    """List all models, the newest first. The last one comes with this release."""
    live = await live_version(connection)
    rows = await connection.fetch(
        "SELECT version, state, made_at FROM models ORDER BY made_at DESC"
    )
    entries = [Entry(r["version"], r["state"], r["made_at"], r["version"] == live) for r in rows]
    return [*entries, Entry(load_model().version, "comes with this release", None, live is None)]


# The silent run.


async def keep_scoring(pool: Pool) -> None:
    """Let the silent model judge new payments, again and again."""
    while True:
        busy = False
        try:
            busy = await score_in_silence(pool) == AT_ONCE
            ran("silent_model")
        except Exception:
            log.exception("the silent model failed, trying again later")
        await asyncio.sleep(0.1 if busy else LOOK_FOR_CHANGES)


async def score_in_silence(pool: Pool) -> int:
    """Let the silent model judge the next payments that it has not seen. Returns how many."""
    async with pool.acquire() as connection:
        row = await connection.fetchrow(
            "SELECT version, file, made_at FROM models WHERE state = 'silent'"
        )
        if row is None:
            return 0
        payments = await connection.fetch(
            "SELECT s.*, d.owner FROM seen s JOIN decisions d USING (decision_id)"
            " WHERE s.at >= $1 AND s.features = $2 AND NOT EXISTS (SELECT 1 FROM silent_answers a"
            "  WHERE a.version = $3 AND a.decision_id = s.decision_id)"
            " ORDER BY s.at LIMIT $4",
            row["made_at"],
            FEATURES_ID,
            row["version"],
            AT_ONCE,
        )
        if not payments:
            return 0
        costs = {
            owner: costs_for(await load_policy(connection, owner))
            for owner in {p["owner"] for p in payments}
        }

        def judge() -> list[tuple[object, ...]]:
            model, found = parse(row["file"]), list[tuple[object, ...]]()
            for p in payments:
                chance = model.chance_of(unpack(p["numbers"]))
                about = p["amount"], p["could_lose"], costs[p["owner"]]
                new, old = (weigh(c, *about).cheapest.value for c in (chance, p["chance"]))
                found.append((model.version, p["decision_id"], chance, new, p["chance"], old))
            return found

        answers = await asyncio.to_thread(judge)
        await connection.executemany(
            "INSERT INTO silent_answers VALUES ($1, $2, $3, $4, $5, $6) ON CONFLICT DO NOTHING",
            answers,
        )
    return len(payments)


# Who decides.


async def gates(connection: Connection, version: str) -> list[Gate]:
    """Run every test for a silent model."""
    row = await connection.fetchrow(
        "SELECT made_at, report, state, clock_timestamp() AS now FROM models WHERE version = $1",
        version,
    )
    if row is None:
        raise NotReady(f"There is no model called {version}.")
    if row["state"] != "silent":
        raise NotReady(f"Model {version} is {row['state']}. Only a silent model can take over.")
    tests = row["report"].get("gates", [])
    found = [Gate(t["name"], t["passed"] is True, t["says"]) for t in tests]
    if not found:
        found = [Gate("training", False, "It has no test results from training.")]
    return [*found, *await _silent_gates(connection, version, row["now"] - row["made_at"])]


async def _silent_gates(connection: Connection, version: str, age: timedelta) -> list[Gate]:
    seen = await connection.fetchrow(
        "SELECT count(*) AS payments, count(*) FILTER (WHERE answer <> $2) AS stops,"
        " count(*) FILTER (WHERE live_answer <> $2) AS live_stops"
        " FROM silent_answers WHERE version = $1",
        version,
        Verdict.ALLOW.value,
    )
    payments, stops, live_stops = seen or (0, 0, 0)
    size = max(payments, 1)
    most = max(live_stops / size * MOST_STOPPED, live_stops / size + MORE_STOPPED)
    known, new_loss, live_loss = await _losses(connection, version)
    return [
        Gate(
            "silent run",
            age >= FULL_SILENT_RUN and payments >= FEWEST_PAYMENTS,
            f"It ran for {age.total_seconds() / 86400:.1f} days on {payments} payments. It needs"
            f" {FULL_SILENT_RUN.days} days and {FEWEST_PAYMENTS} payments.",
        ),
        Gate(
            "payments stopped",
            stops / size <= most,
            f"It would stop {stops / size:.2%} of the payments, and the live model"
            f" {live_stops / size:.2%}. At most {most:.2%} is fine.",
        ),
        Gate(
            "known outcomes",
            known < FEWEST_KNOWN or new_loss <= live_loss,
            f"On {known} payments that we know the truth about, its mistakes would have cost"
            f" {new_loss:.2f}, and those of the live model {live_loss:.2f}."
            + ("" if known >= FEWEST_KNOWN else f" We compare from {FEWEST_KNOWN} on."),
        ),
    ]


async def _losses(connection: Connection, version: str) -> tuple[int, float, float]:
    """Add up what the mistakes of both models would have cost on payments that we know about.

    A payment that was picked by chance stands for all the others that were not.
    """
    rows = await connection.fetch(
        "SELECT decision_id, answer, live_answer FROM silent_answers WHERE version = $1", version
    )
    answers = {row["decision_id"]: (row["answer"], row["live_answer"]) for row in rows}
    since = await connection.fetchval("SELECT made_at FROM models WHERE version = $1", version)
    known, losses, costs = 0, [0.0, 0.0], dict[str, Costs]()
    for lesson in await read_lessons(connection, since):
        if lesson.decision_id not in answers:
            continue
        if lesson.owner not in costs:
            costs[lesson.owner] = costs_for(await load_policy(connection, lesson.owner))
        seen, truth = lesson.seen, lesson.truth
        # With the truth in place of a chance, this is what each answer really costs.
        cost = weigh(float(not truth.fine), seen.amount, seen.could_lose, costs[lesson.owner])
        known += 1
        for n, answer in enumerate(answers[lesson.decision_id]):
            stands_for = truth.weight / (lesson.picked_with or 1)
            losses[n] += getattr(cost, answer) * stands_for
    return known, losses[0], losses[1]


async def promote(pool: Pool, version: str, actor: str) -> list[Gate]:
    """Let a silent model take over, if it passes every test. There is no way around the tests."""
    async with pool.acquire() as connection, connection.transaction():
        await connection.execute("LOCK TABLE model_changes IN EXCLUSIVE MODE")
        found = await gates(connection, version)
        if failed := [gate for gate in found if not gate.passed]:
            raise NotReady("\n".join(f"{gate.name}: {gate.says}" for gate in failed))
        before = await live_version(connection)
        await connection.execute("UPDATE models SET state = 'retired' WHERE version = $1", before)
        await connection.execute("UPDATE models SET state = 'live' WHERE version = $1", version)
        await _change(connection, version, before, actor, "took over")
    return found


async def roll_back(pool: Pool, actor: str) -> str:
    """Bring back the model that decided before the live one. Returns its version.

    The model that we take back can never take over again.
    """
    async with pool.acquire() as connection, connection.transaction():
        await connection.execute("LOCK TABLE model_changes IN EXCLUSIVE MODE")
        live = await live_version(connection)
        if live is None:
            raise NotReady("The live model comes with this release. There is none before it.")
        before: str | None = await connection.fetchval(
            "SELECT replaced FROM model_changes WHERE version = $1 AND why = 'took over'"
            " ORDER BY change_id DESC LIMIT 1",
            live,
        )
        await connection.execute("UPDATE models SET state = 'refused' WHERE version = $1", live)
        await connection.execute("UPDATE models SET state = 'live' WHERE version = $1", before)
        await _change(connection, before, live, actor, "rolled back")
    return before or load_model().version


async def _change(
    connection: Connection, version: str | None, replaced: str | None, actor: str, why: str
) -> None:
    await connection.execute(
        "INSERT INTO model_changes (at, version, replaced, actor, why)"
        " VALUES (clock_timestamp(), $1, $2, $3, $4)",
        version,
        replaced,
        actor,
        why,
    )
