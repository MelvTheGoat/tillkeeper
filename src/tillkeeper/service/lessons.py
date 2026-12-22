"""Keep what the risk model saw, and match it later with what became of the payment.

A new model learns from the numbers of that moment, not from what we know today. They are the ones
that the live model used, so training and live use cannot drift apart.
"""

from array import array
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from hashlib import blake2b

from tillkeeper.contracts import ReasonCode
from tillkeeper.risk.features import NAMES
from tillkeeper.risk.outcomes import CameBack, Truth, what_it_was
from tillkeeper.service.db import Connection

FEATURES_ID = blake2b(" ".join(NAMES).encode(), digest_size=6).hexdigest()
"""Changes with the list of numbers. We never mix numbers from two different lists."""
ANSWERS = {ReasonCode.APPROVED_BY_PERSON: True, ReasonCode.REFUSED_BY_PERSON: False}


@dataclass(frozen=True, slots=True)
class Seen:
    """What the model saw when it judged a payment, and what it said."""

    numbers: tuple[Sequence[float], ...]
    """With what the agent says, and without it."""
    amount: float
    could_lose: float
    """What the agent could still spend in the next 24 hours."""
    model: str
    chance: float


@dataclass(frozen=True, slots=True)
class Lesson:
    """One payment that we know the truth about."""

    decision_id: str
    owner: str
    at: datetime
    seen: Seen
    truth: Truth
    picked_with: float | None
    """The chance with which it was picked for a look back. Empty if it was not picked by chance."""


def pack(numbers: Sequence[Sequence[float]]) -> bytes:
    """Write rows of numbers without losing anything."""
    return b"".join(array("d", row).tobytes() for row in numbers)


def unpack(data: bytes) -> tuple[list[float], ...]:
    """Read them again."""
    flat = array("d")
    flat.frombytes(data)
    return tuple(list(flat[at : at + len(NAMES)]) for at in range(0, len(flat), len(NAMES)))


_LESSONS = """
SELECT d.decision_id, d.owner, s.at, s.numbers, s.amount, s.could_lose, s.model, s.chance,
       d.answer -> 'reasons' -> 0 ->> 'code' AS reason, d.reported,
       coalesce(l.state = 'spent', false) AS paid,
       r.fine, r.chance AS picked_with, f.transfer IS NOT NULL AS money_came_back
FROM seen s JOIN decisions d USING (decision_id)
LEFT JOIN ledger l USING (decision_id)
LEFT JOIN reviews r USING (decision_id)
LEFT JOIN refunds f USING (decision_id)
WHERE s.features = $1 AND s.at > $2
    AND (r.fine IS NOT NULL OR d.reported IS NOT NULL
         OR d.answer -> 'reasons' -> 0 ->> 'code' = ANY ($3))
ORDER BY s.at, d.decision_id
"""


async def read_lessons(connection: Connection, since: datetime) -> list[Lesson]:
    """Return every payment since then that we know the truth about, oldest first."""
    found = []
    for row in await connection.fetch(
        _LESSONS, FEATURES_ID, since, [str(code) for code in ANSWERS]
    ):
        truth = what_it_was(
            CameBack(
                looked_back=row["fine"],
                answered=ANSWERS.get(row["reason"]),
                money_came_back=row["money_came_back"],
                reported=row["reported"],
                paid=row["paid"],
            )
        )
        if truth is not None:
            seen = Seen(
                unpack(row["numbers"]),
                row["amount"],
                row["could_lose"],
                row["model"],
                row["chance"],
            )
            who = row["decision_id"], row["owner"], row["at"]
            found.append(Lesson(*who, seen, truth, row["picked_with"]))
    return found
