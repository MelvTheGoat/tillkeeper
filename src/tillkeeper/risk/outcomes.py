"""Work out from what came back if a payment was fine, and how far to believe it.

Agents and sellers may lie. So an agent's word can only say that a payment went wrong. If the agent
says that all is well, we learn nothing: a hijacked agent would say the same. Silence proves nothing
either. Only a person can say that a payment was fine.
"""

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from pathlib import Path

from tillkeeper.contracts import OutcomeKind
from tillkeeper.risk.memory import COMPLAINTS

FILE = Path(__file__).with_name("outcomes.toml")


class Source(StrEnum):
    """Who or what told us. The most believable first."""

    PERSON_LOOKED_BACK = "person_looked_back"
    PERSON_ANSWERED = "person_answered"
    MONEY_CAME_BACK = "money_came_back"
    AGENT_COMPLAINED = "agent_complained"
    FAILED_BUT_PAID = "failed_but_paid"


@dataclass(frozen=True, slots=True)
class CameBack:
    """Everything that we heard or saw about one payment after the decision."""

    looked_back: bool | None = None
    """A person looked at it afterwards. True if it was fine."""
    answered: bool | None = None
    """A person answered while it waited. True for a yes."""
    money_came_back: bool = False
    """We saw the refund on the blockchain."""
    reported: str | None = None
    """What the agent said last."""
    paid: bool = False
    """The money has left the wallet, as far as we can tell."""


@dataclass(frozen=True, slots=True)
class Truth:
    """What a payment turned out to be."""

    fine: bool
    source: Source
    weight: float
    """How far we believe it, from 0 to 1."""


@cache
def read_weights(path: Path = FILE) -> Mapping[Source, float]:
    """Read how far we believe each source."""
    items = tomllib.loads(path.read_text(encoding="utf-8"))
    weights = {source: float(items[source]["value"]) for source in Source}
    if len(items) != len(weights) or not all(0 <= w <= 1 for w in weights.values()):
        raise ValueError("Give each source one weight between 0 and 1")
    return weights


def what_it_was(back: CameBack) -> Truth | None:
    """Say if a payment was fine. Nothing, if nobody whom we believe has said so."""
    found = _first(back)
    return None if found is None else Truth(*found, read_weights()[found[1]])


def _first(back: CameBack) -> tuple[bool, Source] | None:
    if back.looked_back is not None:
        return back.looked_back, Source.PERSON_LOOKED_BACK
    if back.answered is False:
        return False, Source.PERSON_ANSWERED
    if back.money_came_back:
        return False, Source.MONEY_CAME_BACK
    if back.reported in COMPLAINTS:
        return False, Source.AGENT_COMPLAINED
    if back.reported == OutcomeKind.PAYMENT_FAILED and back.paid:
        return False, Source.FAILED_BUT_PAID
    # A yes comes before the money leaves, so everything that we learn afterwards counts more.
    return (True, Source.PERSON_ANSWERED) if back.answered else None
