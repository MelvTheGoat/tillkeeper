"""What we know about a payee: from the public blockchain and from this installation."""

from collections.abc import Iterator
from datetime import datetime
from itertools import batched
from pathlib import Path
from typing import Annotated

from pydantic import Field
from pydantic_core import from_json

from tillkeeper.contracts import PayeeView
from tillkeeper.contracts.types import Contract, Share, Time
from tillkeeper.risk.memory import AgentMemory
from tillkeeper.risk.trust import PublicFacts, trust_in
from tillkeeper.service.checks import load_policy, load_stops
from tillkeeper.service.db import Connection, Pool, Record
from tillkeeper.service.sanctions import same_form

_LOOK_UP = """
SELECT
    (SELECT coalesce(sum(payments), 0)::bigint FROM paid_payees
        WHERE payee = $2 AND owner = $1 AND ($3::text IS NULL OR agent = $3)) AS paid_by_you,
    (SELECT count(DISTINCT owner) FROM
        (SELECT owner FROM paid_payees WHERE payee = $2 AND owner <> $1 LIMIT 1000) p) AS others,
    (SELECT array_agg(m.memory) FROM paid_payees p JOIN agent_memory m USING (owner, agent)
        WHERE p.payee = $2 AND p.owner = $1) AS memories
"""


class PayeeFactsRow(Contract):
    """One line of a file with public facts."""

    payee: Annotated[str, Field(min_length=1, max_length=256)]
    first_seen: Time
    buyers: Annotated[int, Field(ge=0)]
    careful_buyers: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    buyers_per_day: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    came_back_share: Share
    same_price_share: Share
    until: Time


async def look_up(pool: Pool, owner: str, agent: str | None, payee: str) -> PayeeView:
    """Say what is known about a payee. An agent sees only its own payments to it."""
    payee = same_form(payee)
    async with pool.acquire() as connection, connection.transaction(readonly=True):
        now: datetime = await connection.fetchval("SELECT clock_timestamp()")
        policy = await load_policy(connection, owner)
        stops, sanctioned = await load_stops(connection, owner, payee)
        known = await connection.fetchrow(_LOOK_UP, owner, payee, agent)
        facts = await connection.fetchrow("SELECT * FROM payee_facts WHERE payee = $1", payee)
    public = _public(facts, now)
    memories = known["memories"] or () if known else ()
    complaints = sum(_complaints(text, payee) for text in memories)
    trust = trust_in(public, other_owners=known["others"] if known else 0, complaints=complaints)
    return PayeeView(
        payee=payee,
        trust=trust.score,
        because=trust.because,
        blocked=sanctioned
        or stops.everything
        or payee in stops.payees
        or payee in policy.payees.blocked,
        paid_by_you=known["paid_by_you"] if known else 0,
        complaints=complaints,
        first_seen=facts["first_seen"] if facts else None,
        facts_from=facts["until"].date() if facts else None,
    )


def _public(facts: Record | None, now: datetime) -> PublicFacts | None:
    if facts is None:
        return None
    return PublicFacts(
        age_days=(now - facts["first_seen"]).total_seconds() / 86400,
        buyers=facts["buyers"],
        careful_buyers=facts["careful_buyers"],
        same_price_share=facts["same_price_share"],
    )


async def public_view(pool: Pool, payee: str) -> tuple[datetime, PayeeView, bool]:
    """Say what is public about a payee: the time, the facts, and if it is on the sanctions list.

    What our owners did with it is not public, so it is left out.
    """
    payee = same_form(payee)
    row = await pool.fetchrow(
        "SELECT clock_timestamp() AS now, f.*,"
        " EXISTS (SELECT 1 FROM sanctioned WHERE address = $1) AS sanctioned"
        " FROM (SELECT 1) one LEFT JOIN payee_facts f ON f.payee = $1",
        payee,
    )
    assert row is not None  # noqa: S101 - there is always one row
    facts = row if row["first_seen"] is not None else None
    trust = trust_in(_public(facts, row["now"]), other_owners=0, complaints=0)
    view = PayeeView(
        payee=payee,
        trust=trust.score,
        because=trust.because,
        blocked=row["sanctioned"],
        paid_by_you=0,
        complaints=0,
        first_seen=facts["first_seen"] if facts else None,
        facts_from=facts["until"].date() if facts else None,
    )
    return row["now"], view, row["sanctioned"]


def _complaints(text: str, payee: str) -> int:
    record = AgentMemory.load(from_json(text)).payees.get(payee)
    return record.bad if record else 0


def read_facts(path: Path) -> Iterator[PayeeFactsRow]:
    """Read a file with one payee on each line. A wrong line stops everything."""
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            yield PayeeFactsRow.model_validate_json(line)


async def load_facts(connection: Connection, path: Path) -> int:
    """Replace all public facts with the ones in a file, in one step. Returns how many."""
    count = 0
    async with connection.transaction():
        await connection.execute("DELETE FROM payee_facts")
        for rows in batched(read_facts(path), 5000):
            values = [
                tuple(r.model_copy(update={"payee": same_form(r.payee)}).model_dump().values())
                for r in rows
            ]
            await connection.copy_records_to_table(
                "payee_facts", records=values, columns=list(PayeeFactsRow.model_fields)
            )
            count += len(rows)
    return count
