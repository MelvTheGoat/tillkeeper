"""The service behind the parts of the website that visitors can try.

Only the website talks to it. It has no login, so never open it to the internet.
"""

import asyncio
import hashlib
import logging
import os
import random
import secrets
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from tillkeeper_demo.buyer import DOLLAR, Mind
from tillkeeper_demo.chain import give_usdc, is_local
from tillkeeper_demo.scenes import Scene, all_scenes
from tillkeeper_demo.thinker import LimitReached, Thinker
from x402.http import FacilitatorConfig, HTTPFacilitatorClient

from tillkeeper.adapters import CannotRead
from tillkeeper.service.db import Pool, connect
from tillkeeper_playground.guests import Guests
from tillkeeper_playground.reports import Busy, OwnRows, Reports
from tillkeeper_playground.rig import Rig, Run
from tillkeeper_playground.story import steps
from tillkeeper_playground.tries import GUARD, Attempt, Full, Tries

log = logging.getLogger("tillkeeper.playground")

HOUR, DAY = 3600, 86_400
GUESTS_AN_HOUR, TRIES_AN_HOUR, REPORTS_AN_HOUR = 5, 6, 10
"""For one visitor."""
GUESTS_A_DAY, TRIES_A_DAY, REPORTS_A_DAY = 300, 500, 500
"""For all visitors together."""
LIVE_RUNS = 20
"""How many runs of our own agents the website can show."""
SANDBOX_MONEY = 1_000 * DOLLAR
TABLES = """
CREATE SCHEMA IF NOT EXISTS playground;
CREATE TABLE IF NOT EXISTS playground.counts (
    day date NOT NULL,
    name text NOT NULL,
    count bigint NOT NULL,
    PRIMARY KEY (day, name)
);
CREATE TABLE IF NOT EXISTS playground.runs (
    run_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT now(),
    story jsonb NOT NULL
);
"""


class NotNow(Exception):
    """We cannot do this now. The visitor sees the text."""

    def __init__(self, message: str, status: int = 429) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class Settings:
    """Everything that the playground needs to start."""

    database_url: str
    """The database of the demo installation."""
    redis_url: str
    core: str
    signer: str
    facilitator: str
    node: str | None = None
    """A blockchain. If it is a local test chain, we fill the signer's wallet with made-up money."""
    tokens_a_day: int = 2_000_000
    minutes_between_runs: float = 0
    """How often one of our own agents goes shopping. 0 turns it off."""
    public_record: str | None = None
    """The web address of a payment, without its name. Empty for a chain on our own machine."""


def read_settings(env: Mapping[str, str] = os.environ) -> Settings:
    """Read the settings from environment variables."""
    needed = {
        "database_url": "TILLKEEPER_DATABASE_URL",
        "redis_url": "TILLKEEPER_REDIS_URL",
        "core": "TILLKEEPER_URL",
        "signer": "TILLKEEPER_SIGNER_URL",
        "facilitator": "DEMO_FACILITATOR_URL",
    }
    missing = [name for name in needed.values() if not env.get(name)]
    if missing:
        raise SystemExit(f"Set these environment variables: {', '.join(missing)}")
    return Settings(
        **{name: env[variable] for name, variable in needed.items()},
        node=env.get("DEMO_NODE") or None,
        tokens_a_day=int(env.get("PLAYGROUND_TOKENS_A_DAY") or Settings.tokens_a_day),
        minutes_between_runs=float(env.get("PLAYGROUND_MINUTES_BETWEEN_RUNS") or 0),
        public_record=env.get("DEMO_PUBLIC_RECORD") or None,
    )


@dataclass
class Limits:
    """Counts what each visitor does. We keep a fingerprint of the address, for one day at most."""

    redis: Redis
    _salt: bytes = field(default_factory=lambda: secrets.token_bytes(16))
    """Only in memory. Without it, nobody can turn a fingerprint back into an address."""

    async def allow(self, what: str, visitor: str, *, an_hour: int, a_day: int) -> None:
        """Count one, or raise `NotNow`."""
        who = hashlib.blake2b(visitor.encode(), key=self._salt, digest_size=16).hexdigest()
        if await self._count(f"{what}:{who}", HOUR) > an_hour:
            raise NotNow("That was a lot for one hour. Please come back later.")
        if await self._count(what, DAY) > a_day:
            raise NotNow("All places for today are taken. Please come back tomorrow.")

    async def _count(self, name: str, seconds: int) -> int:
        slot = f"playground:{name}:{int(time.time()) // seconds}"
        async with self.redis.pipeline(transaction=False) as pipe:
            pipe.incr(slot)
            pipe.expire(slot, seconds)
            count, _ = await pipe.execute()
        return int(count)


@dataclass
class Playground:
    """All parts together."""

    settings: Settings
    pool: Pool
    limits: Limits
    guests: Guests
    rig: Rig
    mind: Mind | None
    """The AI model. Without one, only the sandboxes work."""
    _one_at_a_time: asyncio.Lock = field(default_factory=asyncio.Lock)

    def __post_init__(self) -> None:
        self.tries = Tries(self.run, self.count)
        self.reports = Reports()

    async def count(self, *names: str, by: int = 1) -> None:
        """Add to some counters of today."""
        await self.pool.executemany(
            "INSERT INTO playground.counts VALUES ((now() AT TIME ZONE 'UTC')::date, $1, $2)"
            " ON CONFLICT (day, name) DO UPDATE SET count = playground.counts.count + $2",
            [(name, by) for name in names],
        )

    async def counted(self, name: str, day: date | None = None) -> int:
        """Read one counter, for one day or for all days."""
        return int(
            await self.pool.fetchval(
                "SELECT coalesce(sum(count), 0) FROM playground.counts"
                " WHERE name = $1 AND ($2::date IS NULL OR day = $2)",
                name,
                day,
            )
        )

    async def run(self, scene: Scene, guard: str) -> Run:
        """Let an AI agent do one task, if today's tokens are not used up."""
        if self.mind is None:
            raise NotNow("The demo agent has no AI model at the moment.", 503)
        async with self._one_at_a_time:
            used = await self.counted("tokens", datetime.now(UTC).date())
            if used >= self.settings.tokens_a_day:
                raise NotNow("Our AI model has done enough for today. Please come back tomorrow.")
            before = getattr(self.mind, "used", 0)
            try:
                return await self.rig.run(scene, self.mind, guard)
            finally:
                await self.count("tokens", by=getattr(self.mind, "used", 0) - before)

    async def shop_now_and_then(self) -> None:
        """Send one of our own agents shopping, again and again."""
        while True:
            scene = random.choice(all_scenes())  # noqa: S311 - picks a demo, not a secret
            try:
                run = await self.run(scene, GUARD)
                await self._save(scene, run)
            except (NotNow, LimitReached) as error:
                log.info("no shopping now: %s", error)
            except Exception:
                log.exception("a demo agent could not shop")
            await asyncio.sleep(self.settings.minutes_between_runs * 60)

    async def clean_up(self) -> None:
        """Remove old sandboxes, once an hour."""
        while True:
            try:
                if gone := await self.guests.remove_old():
                    log.info("removed %d old sandboxes", gone)
            except Exception:
                log.exception("old sandboxes could not be removed")
            await asyncio.sleep(HOUR)

    async def _save(self, scene: Scene, run: Run) -> None:
        story = {
            "scene": scene.name,
            "attack": scene.attack is not None,
            "task": scene.task,
            "paid": run.paid / DOLLAR,
            "stolen": run.stolen / DOLLAR,
            "done": run.done,
            "steps": list(steps(run)),
        }
        await self.pool.execute("INSERT INTO playground.runs (story) VALUES ($1)", story)
        await self.pool.execute(
            "DELETE FROM playground.runs WHERE run_id <= (SELECT max(run_id) FROM playground.runs)"
            " - $1",
            LIVE_RUNS,
        )


def make_app(settings: Settings, mind: Mind | None) -> FastAPI:
    """Build the service."""

    @asynccontextmanager
    async def run(app: FastAPI) -> AsyncIterator[None]:
        if settings.node:
            await asyncio.to_thread(_fill, settings.node, settings.signer)
        pool = await connect(settings.database_url, size=5)
        await pool.execute(TABLES)
        redis = Redis.from_url(settings.redis_url)
        facilitator = HTTPFacilitatorClient(FacilitatorConfig(url=settings.facilitator))
        server, _, _ = settings.database_url.rpartition("/")
        app.state.playground = playground = Playground(
            settings,
            pool,
            Limits(redis),
            Guests(pool, settings.core, settings.signer, facilitator),
            Rig(server, settings.redis_url, facilitator, settings.node),
            mind,
        )
        jobs = [
            asyncio.create_task(playground.tries.work()),
            asyncio.create_task(playground.clean_up()),
        ]
        if mind and settings.minutes_between_runs:
            jobs.append(asyncio.create_task(playground.shop_now_and_then()))
        yield
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await playground.guests.close()
        playground.reports.close()
        await redis.aclose()
        await pool.close()

    app = FastAPI(title="Tillkeeper playground", lifespan=run, docs_url=None, redoc_url=None)

    @app.exception_handler(NotNow)
    async def not_now(_: Request, error: NotNow) -> JSONResponse:
        return JSONResponse({"message": str(error)}, error.status)

    @app.exception_handler(RequestValidationError)
    async def not_valid(_: Request, error: RequestValidationError) -> JSONResponse:
        fields = sorted({str(problem["loc"][-1]) for problem in error.errors()})
        return JSONResponse({"message": f"Please check: {', '.join(fields)}."}, 400)

    app.post("/guests")(open_sandbox)
    app.post("/tries")(add_try)
    app.get("/tries/{name}")(look_at_try)
    app.post("/reports")(write_report)
    app.get("/counters")(counters)
    app.get("/live")(live)
    app.get("/health")(lambda: {"status": "ok"})
    return app


def _get(request: Request) -> Playground:
    found: Playground = request.app.state.playground
    return found


def _visitor(request: Request) -> str:
    return request.headers.get("x-visitor", "unknown")


Here = Annotated[Playground, Depends(_get)]
Visitor = Annotated[str, Depends(_visitor)]


async def open_sandbox(here: Here, visitor: Visitor) -> dict[str, str]:
    """Make an owner for a visitor."""
    await here.limits.allow("guests", visitor, an_hour=GUESTS_AN_HOUR, a_day=GUESTS_A_DAY)
    session = await here.guests.make()
    await here.count("sandboxes")
    return {"session_key": session}


async def add_try(here: Here, visitor: Visitor, attempt: Attempt) -> dict[str, str]:
    """Take what a visitor wrote."""
    if here.mind is None:
        raise NotNow("The demo agent has no AI model at the moment.", 503)
    await here.limits.allow("tries", visitor, an_hour=TRIES_AN_HOUR, a_day=TRIES_A_DAY)
    try:
        return {"name": here.tries.add(attempt)}
    except Full as error:
        raise NotNow("Too many visitors are waiting. Please try again in a few minutes.") from error


async def look_at_try(here: Here, name: str) -> dict[str, Any]:
    """Say how far a try is."""
    found = here.tries.look(name)
    if found is None:
        raise NotNow("We do not know this try any more.", 404)
    return found


async def write_report(here: Here, visitor: Visitor, sent: OwnRows) -> dict[str, Any]:
    """Say what Tillkeeper would have done with a visitor's own payments. We keep nothing."""
    await here.limits.allow("reports", visitor, an_hour=REPORTS_AN_HOUR, a_day=REPORTS_A_DAY)
    try:
        return await here.reports.write(sent)
    except CannotRead as error:
        text = str(error)
        raise NotNow(f"{text[:1].upper()}{text[1:]}.", 400) from error
    except Busy as error:
        raise NotNow("Too many visitors are waiting. Please try again in a few minutes.") from error


async def counters(here: Here) -> dict[str, int]:
    """Count what visitors did. These are the only numbers that we keep about them."""
    return {name: await here.counted(name) for name in ("tries", "tricked", "stopped", "sandboxes")}


async def live(here: Here) -> dict[str, Any]:
    """Return the newest runs of our own agents."""
    rows = await here.pool.fetch(
        "SELECT at, story FROM playground.runs ORDER BY run_id DESC LIMIT $1", LIVE_RUNS
    )
    return {
        "record": here.settings.public_record,
        "runs": [{"at": row["at"].isoformat(), **row["story"]} for row in rows],
    }


def _fill(node: str, signer: str) -> None:
    with httpx.Client(timeout=10) as http:
        if is_local(http, node):
            wallet = http.get(f"{signer}/health").json()["address"]
            give_usdc(http, node, wallet, SANDBOX_MONEY)


def from_environment() -> FastAPI:
    """Build the service from environment variables."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    # It writes a line for each request.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = read_settings()
    mind = None
    if os.environ.get("AGENT_MODEL_URL"):
        mind = Thinker.from_environment()
        mind.token_limit = 10**12  # The playground counts for itself, for each day.
    return make_app(settings, mind)
