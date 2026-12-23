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
GONE = (OSError, asyncpg.PostgresConnectionError, asyncpg.InterfaceError)
"""What we see if the database cannot be reached, does not answer in time, or is shutting down."""


async def connect(url: str, *, size: int = 10, longest: float | None = None) -> Pool:
    """Open a pool of connections that read and write JSON as Python data.

    `longest` is how many seconds one question may take. Without it, one that hangs waits for ever.
    """

    async def prepare(connection: RawConnection) -> None:
        await connection.set_type_codec(
            "jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads
        )

    async def nothing(_: RawConnection) -> None:
        """Skip the usual question to the database after each use. It costs time on each check.

        It would undo settings and locks of a session, and we make none. A test looks for them. An
        open transaction is still rolled back before this.
        """

    return await asyncpg.create_pool(
        url, min_size=1, max_size=size, init=prepare, reset=nothing, command_timeout=longest
    )


async def migrate(pool: Pool) -> None:
    """Bring the tables up to date. Safe to run from several servers at once.

    If they are up to date, it only reads. So the service can run as a database user who may not
    change tables. See `let_use`.
    """
    folder = files("tillkeeper.service").joinpath("migrations")
    scripts = sorted((s for s in folder.iterdir() if s.name.endswith(".sql")), key=str)
    if await pool.fetchval("SELECT to_regclass('migrations') IS NOT NULL"):
        done = {row["name"] for row in await pool.fetch("SELECT name FROM migrations")}
        if {script.name for script in scripts} <= done:
            return
    async with pool.acquire() as connection, connection.transaction():
        await connection.execute("SELECT pg_advisory_xact_lock($1)", _MIGRATION_LOCK)
        await connection.execute("CREATE TABLE IF NOT EXISTS migrations (name text PRIMARY KEY)")
        done = {row["name"] for row in await connection.fetch("SELECT name FROM migrations")}
        for script in scripts:
            if script.name not in done:
                await connection.execute(script.read_text(encoding="utf-8"))
                await connection.execute("INSERT INTO migrations VALUES ($1)", script.name)


async def let_use(pool: Pool, user: str) -> None:
    """Give a database user what the service needs, and nothing more.

    This user cannot change or remove what is in the event log, and cannot turn that rule off.
    """
    async with pool.acquire() as connection, connection.transaction():
        name = await connection.fetchval("SELECT quote_ident($1)", user)
        for right in (
            "USAGE ON SCHEMA public",
            "SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public",
        ):
            await connection.execute(f"GRANT {right} TO {name}")
        await connection.execute(f"REVOKE UPDATE, DELETE ON events FROM {name}")
        await connection.execute(f"REVOKE INSERT, UPDATE, DELETE ON migrations FROM {name}")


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
