"""Questions to a person: what is open, what was answered, and which payments wait for which.

Every function that changes something must run in a transaction that holds the owner's lock.
"""

import secrets
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from tillkeeper.contracts import Decision
from tillkeeper.contracts.types import Contract, Name, Time
from tillkeeper.risk.decide import ANSWER_COUNTS_FOR, Question, State
from tillkeeper.risk.explain import Covers
from tillkeeper.service.db import Connection, Pool
from tillkeeper.service.webhooks import announce


async def that_count(
    connection: Connection, owner: str, agent: str, now: datetime
) -> list[Question]:
    """Return the open questions about an agent, and the answers that still count."""
    rows = await connection.fetch(
        "SELECT question_id, covers, payee, amount, chance, state FROM questions"
        " WHERE owner = $1 AND agent = $2 AND until > $3"
        " AND covers <> 'payment' AND state <> 'unanswered' ORDER BY until DESC",
        owner,
        agent,
        now,
    )
    return [
        Question(
            row["question_id"],
            Covers(row["covers"]),
            row["payee"],
            row["amount"],
            row["chance"],
            State(row["state"]),
        )
        for row in rows
    ]


async def ask(
    connection: Connection,
    owner: str,
    agent: str,
    covers: Covers,
    payee: str,
    amount: float,
    chance: float,
    now: datetime,
    until: datetime,
) -> str:
    """Write down a new question. Returns its ID."""
    question_id = f"que_{secrets.token_hex(12)}"
    await connection.execute(
        "INSERT INTO questions (question_id, owner, agent, covers, payee, amount, chance, state,"
        " opened_at, until) VALUES ($1, $2, $3, $4, $5, $6, $7, 'open', $8, $9)",
        question_id,
        owner,
        agent,
        covers.value,
        payee,
        amount,
        chance,
        now,
        until,
    )
    return question_id


async def answer(
    connection: Connection,
    question_id: str,
    name: str,
    now: datetime,
    *,
    approve: bool,
    amount: float,
    collect_until: datetime,
) -> bool:
    """Save a person's answer. Returns False if there was one before, or if it comes too late.

    After a yes, the agent must collect the other payments that wait for this answer. After a no,
    they are closed as soon as somebody looks at them.
    """
    state = State.APPROVED if approve else State.REFUSED
    owner = await connection.fetchval(
        "UPDATE questions SET state = $2, answered_by = $3, until = $4,"
        " amount = greatest(amount, $5)"
        " WHERE question_id = $1 AND state = 'open' AND until > $6 RETURNING owner",
        question_id,
        state.value,
        name,
        now + ANSWER_COUNTS_FOR,
        amount,
        now,
    )
    if owner is None:
        return False
    await _closed(connection, owner, question_id, state.value, name, now)
    await connection.execute(
        "UPDATE decisions SET answer_by = $2 WHERE question_id = $1 AND verdict = 'hold'",
        question_id,
        collect_until if approve else now,
    )
    return True


async def give_up(connection: Connection, question_id: str, now: datetime) -> None:
    """Nobody answered in time."""
    owner = await connection.fetchval(
        "UPDATE questions SET state = 'unanswered' WHERE question_id = $1 AND state = 'open'"
        " RETURNING owner",
        question_id,
    )
    if owner is not None:
        await _closed(connection, owner, question_id, "unanswered", None, now)


async def _closed(
    connection: Connection,
    owner: str,
    question_id: str,
    state: str,
    name: str | None,
    now: datetime,
) -> None:
    data = {"question_id": question_id, "answer": state, "answered_by": name}
    await announce(connection, owner, "hold.closed", data, now)


async def closes_at(connection: Connection, question_id: str) -> datetime:
    """Return when an open question closes."""
    until: datetime = await connection.fetchval(
        "SELECT until FROM questions WHERE question_id = $1", question_id
    )
    return until


async def answer_to(connection: Connection, question_id: str) -> tuple[State, str] | None:
    """Return what a person said and who it was. Nothing if there is no answer."""
    row = await connection.fetchrow(
        "SELECT state, answered_by FROM questions WHERE question_id = $1", question_id
    )
    if row is None or row["answered_by"] is None:
        return None
    return State(row["state"]), row["answered_by"]


_IF_YES = {
    Covers.PAYMENT: "Only this payment is made.",
    Covers.PAYEE: "This payment is made. For 24 hours, {agent} may also make other payments to this"
    " payee, if none is larger than this one and all of them fit your limits.",
    Covers.NEW_PAYEE: "This payment is made. From now on, this payee is approved for all your"
    " agents, for payments up to this amount. Your limits still hold.",
    Covers.AGENT: "This payment is made. For 24 hours, we do not stop {agent} for unusual spending,"
    " times or places, if no payment is larger than this one and all of them fit your limits.",
}
_IF_NO = {
    Covers.PAYMENT: "Nothing is paid.",
    Covers.PAYEE: "Nothing is paid. For 24 hours, {agent} cannot pay this payee.",
    Covers.NEW_PAYEE: "Nothing is paid. For 24 hours, none of your agents can pay this payee.",
    Covers.AGENT: "Nothing is paid. For 24 hours, we block unusual payments by {agent} without"
    " asking you. To stop the agent fully, use its stop switch.",
}
IF_NO_ANSWER = "Nothing is paid."


class Held(Contract):
    """A payment that waits for a person, and what the answer would do."""

    question_id: Name
    decision: Decision
    agent: Name
    request: dict[str, Any]
    """The task, the payee and the rest of what the agent asked for. Secrets are hidden."""
    answer_by: Time
    covers: Covers
    """What the answer counts for: only this payment, the payee, or the agent."""
    waiting: int = 1
    """How many payments wait for this answer, with this one."""
    if_yes: str
    if_no: str
    if_no_answer: str = IF_NO_ANSWER


def show(data: Mapping[str, Any]) -> Held:
    """Show a held payment to a person, with what a yes and a no would do."""
    covers, agent = Covers(data["covers"]), data["agent"]
    if_yes, if_no = _IF_YES[covers].format(agent=agent), _IF_NO[covers].format(agent=agent)
    return Held.model_validate({**data, "if_yes": if_yes, "if_no": if_no})


_WAITING = """
SELECT * FROM (
    SELECT DISTINCT ON (question_id) question_id, d.answer AS decision, d.agent,
        d.request - 'mandate' AS request,
           d.answer_by, q.covers, count(*) OVER (PARTITION BY question_id) AS waiting
    FROM decisions d JOIN questions q USING (question_id)
    WHERE d.owner = $1 AND d.verdict = 'hold' AND d.answer_by > clock_timestamp()
        AND q.state = 'open'
    ORDER BY question_id, d.decided_at
) held ORDER BY answer_by LIMIT 500
"""


async def waiting_for(pool: Pool, owner: str) -> list[Held]:
    """List what waits for an answer, the most urgent first.

    Payments that wait for the same answer are listed once, with the first of them.
    """
    return [show(dict(row)) for row in await pool.fetch(_WAITING, owner)]
