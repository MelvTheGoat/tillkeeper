"""The database: connections, migrations and the event log."""

import json
from datetime import datetime
from importlib.resources import files
from typing import Any

import asyncpg

type RawConnection = asyncpg.Connection[asyncpg.Record]
type Connection = RawConnection | asyncpg.pool.PoolConnectionProxy[asyncpg.Record]
type Record = asyncpg.Record
type Pool = asyncpg.Pool[asyncpg.Record]

_MIGRATION_LOCK = 402402


async def connect(url: str, *, size: int = 10) -> Pool:
    """Open a pool of connections that read and write JSON as Python data."""

    async def prepare(connection: RawConnection) -> None:
        await connection.set_type_codec(
            "jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads
        )

    return await asyncpg.create_pool(url, min_size=1, max_size=size, init=prepare)


async def migrate(pool: Pool) -> None:
    """Bring the tables up to date. Safe to run from several servers at once."""
    scripts = sorted(files("tillkeeper.service").joinpath("migrations").iterdir(), key=str)
    async with pool.acquire() as connection, connection.transaction():
        await connection.execute("SELECT pg_advisory_xact_lock($1)", _MIGRATION_LOCK)
        await connection.execute("CREATE TABLE IF NOT EXISTS migrations (name text PRIMARY KEY)")
        done = {row["name"] for row in await connection.fetch("SELECT name FROM migrations")}
        for script in scripts:
            if script.name.endswith(".sql") and script.name not in done:
                await connection.execute(script.read_text(encoding="utf-8"))
                await connection.execute("INSERT INTO migrations VALUES ($1)", script.name)


async def log_event(
    connection: Connection,
    *,
    at: datetime,
    owner: str,
    kind: str,
    actor: str,
    decision_id: str | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    """Add one line to the log. Call it in the same transaction as the change it describes."""
    await connection.execute(
        "INSERT INTO events (at, owner, kind, actor, decision_id, data)"
        " VALUES ($1, $2, $3, $4, $5, $6)",
        at,
        owner,
        kind,
        actor,
        decision_id,
        data or {},
    )
