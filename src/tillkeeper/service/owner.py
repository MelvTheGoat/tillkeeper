"""What only a person may do: change the policy, stop things, make keys and see everything."""

import re
from datetime import datetime
from enum import StrEnum
from typing import Any

from tillkeeper.contracts import (
    BudgetLeft,
    Decision,
    ErrorCode,
    PolicyError,
    TillkeeperError,
    read_policy,
)
from tillkeeper.contracts.types import Contract, Currency, Money, Name, Time
from tillkeeper.service import budget, login
from tillkeeper.service.checks import load_policy
from tillkeeper.service.db import Connection, Pool, log_event
from tillkeeper.service.login import PersonCaller

_ADDRESS = re.compile(r"0[xX][0-9a-fA-F]{40}")


class StopKind(StrEnum):
    """What a stop switch stops."""

    ALL = "all"
    AGENT = "agent"
    PAYEE = "payee"


class Stop(Contract):
    """One stop switch that is on."""

    kind: StopKind
    target: str = ""


class Budget(Contract):
    """An agent's budget."""

    agent: Name
    currency: Currency
    per_payment: Money | None
    lines: tuple[BudgetLeft, ...]
    most_it_could_lose_in_24_hours: Money
    """If the agent were fully hijacked, counting money already set aside."""


class Held(Contract):
    """A payment that waits for a person."""

    decision: Decision
    agent: Name
    request: dict[str, Any]
    answer_by: Time


async def read_budget(pool: Pool, owner: str, agent: str) -> Budget:
    """Work out what an agent may still spend."""
    async with pool.acquire() as connection, connection.transaction():
        now: datetime = await connection.fetchval("SELECT clock_timestamp()")
        policy = await load_policy(connection, owner)
        lines = await budget.read_lines(connection, owner, agent, policy, now)
    caps = [limits.per_payment for _, _, limits in budget.levels(policy, agent)]
    return Budget(
        agent=agent,
        currency=policy.currency,
        per_payment=min((c for c in caps if c is not None), default=None),
        lines=tuple(line.show() for line in lines),
        most_it_could_lose_in_24_hours=budget.most_it_could_lose(lines),
    )


async def add_policy(
    connection: Connection, owner: str, text: str, actor: str, now: datetime
) -> int:
    """Check a policy and put it in force. Returns its version number."""
    try:
        read_policy(text)
    except PolicyError as error:
        raise TillkeeperError(ErrorCode.INVALID_REQUEST, *str(error).splitlines()) from error
    version: int = await connection.fetchval(
        "INSERT INTO policies (owner, version, text, created_by)"
        " SELECT $1, coalesce(max(version), 0) + 1, $2, $3 FROM policies WHERE owner = $1"
        " RETURNING version",
        owner,
        text,
        actor,
    )
    await log_event(
        connection,
        at=now,
        owner=owner,
        kind="policy_changed",
        actor=actor,
        data={"version": version, "text": text},
    )
    return version


class OwnerActions:
    """Every action here needs a person's login. An agent's key cannot get this far."""

    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def policy(self, person: PersonCaller) -> tuple[int, str]:
        """Return the policy in force and its version."""
        row = await self._pool.fetchrow(
            "SELECT version, text FROM policies WHERE owner = $1 ORDER BY version DESC LIMIT 1",
            person.owner,
        )
        if row is None:
            raise TillkeeperError(ErrorCode.NOT_FOUND)
        return row["version"], row["text"]

    async def set_policy(self, person: PersonCaller, text: str) -> int:
        """Replace the policy."""
        async with self._pool.acquire() as connection, connection.transaction():
            now = await budget.lock_owner(connection, person.owner)
            return await add_policy(connection, person.owner, text, f"person:{person.name}", now)

    async def stops(self, person: PersonCaller) -> list[Stop]:
        """List the stop switches that are on."""
        rows = await self._pool.fetch(
            "SELECT kind, target FROM stops WHERE owner = $1 ORDER BY kind, target", person.owner
        )
        return [Stop(kind=row["kind"], target=row["target"]) for row in rows]

    async def set_stop(self, person: PersonCaller, stop: Stop, *, on: bool) -> None:
        """Turn a stop switch on or off."""
        if (stop.kind is StopKind.ALL) != (stop.target == ""):
            raise TillkeeperError(
                ErrorCode.INVALID_REQUEST, "target: name an agent or a payee, or leave out for all"
            )
        target = stop.target.lower() if _ADDRESS.fullmatch(stop.target) else stop.target
        async with self._pool.acquire() as connection, connection.transaction():
            now = await budget.lock_owner(connection, person.owner)
            if on:
                await connection.execute(
                    "INSERT INTO stops (owner, kind, target, created_by) VALUES ($1, $2, $3, $4)"
                    " ON CONFLICT DO NOTHING",
                    person.owner,
                    stop.kind.value,
                    target,
                    person.name,
                )
            else:
                await connection.execute(
                    "DELETE FROM stops WHERE owner = $1 AND kind = $2 AND target = $3",
                    person.owner,
                    stop.kind.value,
                    target,
                )
            await log_event(
                connection,
                at=now,
                owner=person.owner,
                kind="stopped" if on else "started",
                actor=f"person:{person.name}",
                data={"kind": stop.kind.value, "target": target},
            )

    async def make_key(self, person: PersonCaller, agent: str) -> tuple[str, str]:
        """Make a key for an agent."""
        async with self._pool.acquire() as connection, connection.transaction():
            now = await budget.lock_owner(connection, person.owner)
            key_id, key = await login.make_agent_key(connection, person, agent)
            await self._log_key(connection, person, "key_made", key_id, agent, now)
            return key_id, key

    async def revoke_key(self, person: PersonCaller, key_id: str) -> None:
        """Turn off an agent's key."""
        async with self._pool.acquire() as connection, connection.transaction():
            now = await budget.lock_owner(connection, person.owner)
            agent = await login.revoke_agent_key(connection, person, key_id, now)
            await self._log_key(connection, person, "key_revoked", key_id, agent, now)

    async def holds(self, person: PersonCaller) -> list[Held]:
        """List payments that wait for an answer, the most urgent first."""
        rows = await self._pool.fetch(
            "SELECT answer, agent, request, answer_by FROM decisions WHERE owner = $1"
            " AND verdict = 'hold' AND answer_by > clock_timestamp() ORDER BY answer_by LIMIT 500",
            person.owner,
        )
        return [
            Held(
                decision=Decision.model_validate(row["answer"]),
                agent=row["agent"],
                request=row["request"],
                answer_by=row["answer_by"],
            )
            for row in rows
        ]

    @staticmethod
    async def _log_key(
        connection: Connection,
        person: PersonCaller,
        kind: str,
        key_id: str,
        agent: str,
        now: datetime,
    ) -> None:
        await log_event(
            connection,
            at=now,
            owner=person.owner,
            kind=kind,
            actor=f"person:{person.name}",
            data={"key_id": key_id, "agent": agent},
        )


async def create_owner(pool: Pool, owner: str, name: str, password: str, policy: str) -> None:
    """Set up a new owner with one person and a first policy."""
    if len(password) < 12:
        raise TillkeeperError(ErrorCode.INVALID_REQUEST, "password: use at least 12 characters")
    async with pool.acquire() as connection, connection.transaction():
        now: datetime = await connection.fetchval("SELECT clock_timestamp()")
        await connection.execute("INSERT INTO owners (owner) VALUES ($1)", owner)
        await connection.execute(
            "INSERT INTO people VALUES ($1, $2, $3)", owner, name, login.hash_password(password)
        )
        await add_policy(connection, owner, policy, f"person:{name}", now)
