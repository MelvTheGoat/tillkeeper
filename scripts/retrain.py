"""Train a new risk model on what became of real payments, and let it run in silence.

It reads the database in TILLKEEPER_DATABASE_URL. The first run simulates the worlds that it trains
on, which takes about ten minutes. Later runs take a few minutes. With --every-days it keeps going.
"""

import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from tillkeeper_research.retrain import learn
from tillkeeper_research.sim.settings import read_settings

from tillkeeper.risk.model import CURRENT
from tillkeeper.service.config import read_settings as read_service_settings
from tillkeeper.service.db import Pool, connect, migrate
from tillkeeper.service.lessons import read_lessons
from tillkeeper.service.models import NotReady, add_silent, live_version, promote

ROOT = Path(__file__).parent.parent
LOOK_BACK = timedelta(days=365)
FEWEST_LESSONS = 20
"""With fewer new lessons, a new model would be the old one with other noise."""


async def once(pool: Pool, folder: Path, *, anyway: bool = False) -> str | None:
    """Train one model, if there is enough to learn. Returns its version."""
    async with pool.acquire() as connection:
        now: datetime = await connection.fetchval("SELECT clock_timestamp()")
        lessons = await read_lessons(connection, now - LOOK_BACK)
        last = await connection.fetchval("SELECT max(made_at) FROM models")
        version = await live_version(connection)
        file = await connection.fetchval("SELECT file FROM models WHERE version = $1", version)
    # A person can also talk about an older payment. So this may count too few, but never too many.
    new = [lesson for lesson in lessons if last is None or lesson.at > last]
    print(f"{len(lessons)} lessons, {len(new)} of them new")
    if len(new) < FEWEST_LESSONS and not anyway:
        print(f"Nothing to do. A new model needs {FEWEST_LESSONS} new lessons.")
        return None
    live = json.loads(file or CURRENT.read_text())
    name = f"{now.astimezone(UTC):%Y-%m-%d.%H%M}"
    settings = read_settings(ROOT / "results/payments.json")
    text, report = await asyncio.to_thread(learn, name, lessons, live, settings, folder)
    await add_silent(pool, text, report)
    print(json.dumps(report, indent=2))
    print(f"Model {name} now runs in silence.")
    return name


async def try_to_promote(pool: Pool) -> None:
    """Let the silent model take over, if it is ready."""
    version = await pool.fetchval("SELECT version FROM models WHERE state = 'silent'")
    if version is None:
        return
    try:
        await promote(pool, version, "trainer")
        print(f"Model {version} took over.")
    except NotReady as reasons:
        print(f"Model {version} stays silent.\n{reasons}")


async def main() -> None:
    """Read the options and start."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--every-days", type=int, help="train again after so many days, forever")
    parser.add_argument(
        "--promote", action="store_true", help="let a model that is ready take over"
    )
    parser.add_argument("--anyway", action="store_true", help="train even with few new lessons")
    parser.add_argument("--folder", type=Path, default=ROOT / "data/training")
    options = parser.parse_args()
    pool = await connect(read_service_settings().database_url, size=2)
    await migrate(pool)
    day = 0
    while True:
        if options.promote:
            await try_to_promote(pool)
        if day % (options.every_days or 1) == 0:
            await once(pool, options.folder, anyway=options.anyway)
        if not options.every_days:
            break
        day += 1
        await asyncio.sleep(timedelta(days=1).total_seconds())
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
