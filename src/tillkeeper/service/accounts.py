"""Owners and the people who may log in for them. Only whoever runs Tillkeeper changes these."""

import asyncio
from collections.abc import Sequence
from datetime import datetime

from asyncpg import UniqueViolationError
from pydantic import TypeAdapter, ValidationError

from tillkeeper.contracts import ErrorCode, TillkeeperError
from tillkeeper.contracts.types import Name
from tillkeeper.service.db import Connection, Pool, log_event
from tillkeeper.service.login import LONGEST_PASSWORD, hash_password
from tillkeeper.service.owner import add_policy

SHORTEST_PASSWORD = 12
_NAME: TypeAdapter[str] = TypeAdapter(Name)

_BY_DECISION = ("refunds", "seen", "silent_answers")
_BY_OWNER = (
    "events",
    "mandate_uses",
    "reviews",
    "review_days",
    "ledger",
    "decisions",
    "questions",
    "webhooks",
    "warnings",
    "forecast_checks",
    "agent_memory",
    "paid_payees",
    "paid_prices",
    "stops",
    "policies",
    "agent_keys",
    "sessions",
    "people",
    "owners",
)
"""In an order in which nothing points to a row that is gone."""


async def create_owner(pool: Pool, owner: str, name: str, password: str, policy: str) -> None:
    """Set up a new owner with one person and a first policy."""
    check_name("owner", owner)
    saved = await _hash(name, password)
    try:
        async with pool.acquire() as connection, connection.transaction():
            now = await _now(connection)
            await connection.execute("INSERT INTO owners (owner) VALUES ($1)", owner)
            await connection.execute("INSERT INTO people VALUES ($1, $2, $3)", owner, name, saved)
            await add_policy(connection, owner, policy, f"person:{name}", now)
    except UniqueViolationError as error:
        raise _wrong(f"owner: there is already an owner called {owner}") from error


async def add_person(pool: Pool, owner: str, name: str, password: str) -> None:
    """Let one more person log in for an owner."""
    saved = await _hash(name, password)
    async with pool.acquire() as connection, connection.transaction():
        if not await connection.fetchval("SELECT 1 FROM owners WHERE owner = $1", owner):
            raise _wrong("owner: there is no owner with this name")
        added = await connection.fetchval(
            "INSERT INTO people VALUES ($1, $2, $3) ON CONFLICT DO NOTHING RETURNING name",
            *(owner, name, saved),
        )
        if added is None:
            raise _wrong("name: this person can log in already")
        await _log(connection, owner, "person_added", name)


async def set_password(pool: Pool, owner: str, name: str, password: str) -> None:
    """Give a person a new password, and end all their sessions."""
    saved = await _hash(name, password)
    async with pool.acquire() as connection, connection.transaction():
        found = await connection.fetchval(
            "UPDATE people SET password_hash = $3 WHERE owner = $1 AND name = $2 RETURNING name",
            *(owner, name, saved),
        )
        if found is None:
            raise _nobody()
        await _end_sessions(connection, owner, name)
        await _log(connection, owner, "password_changed", name)


async def remove_person(pool: Pool, owner: str, name: str) -> None:
    """Let a person no longer log in. The keys that they made for agents go on working."""
    async with pool.acquire() as connection, connection.transaction():
        # Locked, so that the last two people cannot be removed at the same moment.
        people = await connection.fetch(
            "SELECT name FROM people WHERE owner = $1 ORDER BY name FOR UPDATE", owner
        )
        if name not in {row["name"] for row in people}:
            raise _nobody()
        if len(people) == 1:
            raise _wrong("name: this is the last person who can log in. Add another one first")
        await _end_sessions(connection, owner, name)
        await connection.execute("DELETE FROM people WHERE owner = $1 AND name = $2", owner, name)
        await _log(connection, owner, "person_removed", name)


async def remove_owner(pool: Pool, owner: str) -> None:
    """Remove an owner and everything that we know about them, the event log too."""
    async with pool.acquire() as connection, connection.transaction():
        if not await remove_owners(connection, [owner]):
            raise _wrong("owner: there is no owner with this name")


async def remove_owners(connection: Connection, owners: Sequence[str]) -> int:
    """Remove everything about these owners. Returns how many of them there were."""
    for table in _BY_DECISION:
        await connection.execute(
            f"DELETE FROM {table} WHERE decision_id IN"  # noqa: S608 - our own names
            " (SELECT decision_id FROM decisions WHERE owner = ANY($1))",
            owners,
        )
    await connection.execute(
        "DELETE FROM webhook_messages WHERE webhook_id IN"
        " (SELECT webhook_id FROM webhooks WHERE owner = ANY($1))",
        owners,
    )
    # The service can only add to the log. Only the user who owns the tables can turn that rule off.
    await connection.execute("ALTER TABLE events DISABLE TRIGGER events_add_only")
    for table in _BY_OWNER:
        done = await connection.execute(
            f"DELETE FROM {table} WHERE owner = ANY($1)",  # noqa: S608 - our own names
            owners,
        )
    await connection.execute("ALTER TABLE events ENABLE TRIGGER events_add_only")
    return int(done.removeprefix("DELETE "))


async def _hash(name: str, password: str) -> str:
    """Check a new name and password by the rules of the login. Else nobody could use them."""
    check_name("name", name)
    if len(password) < SHORTEST_PASSWORD:
        raise _wrong(f"password: use at least {SHORTEST_PASSWORD} characters")
    if len(password) > LONGEST_PASSWORD:
        raise _wrong(f"password: use at most {LONGEST_PASSWORD} characters")
    return await asyncio.to_thread(hash_password, password)


def check_name(field: str, name: str) -> None:
    """Refuse a name that the API would refuse later."""
    try:
        _NAME.validate_python(name)
    except ValidationError as error:
        raise _wrong(f"{field}: use letters, digits, and . _ : - inside, at most 128") from error


def _wrong(why: str) -> TillkeeperError:
    return TillkeeperError(ErrorCode.INVALID_REQUEST, why)


def _nobody() -> TillkeeperError:
    return _wrong("name: this owner has nobody with this name")


async def _now(connection: Connection) -> datetime:
    now: datetime = await connection.fetchval("SELECT clock_timestamp()")
    return now


async def _end_sessions(connection: Connection, owner: str, name: str) -> None:
    await connection.execute("DELETE FROM sessions WHERE owner = $1 AND name = $2", owner, name)


async def _log(connection: Connection, owner: str, kind: str, name: str) -> None:
    await log_event(
        connection,
        at=await _now(connection),
        owner=owner,
        kind=kind,
        actor="operator",
        data={"name": name},
    )
