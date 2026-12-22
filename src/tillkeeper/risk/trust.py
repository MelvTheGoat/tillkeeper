"""How much is known in favour of a payee, as a score from 0 to 100.

Buyers are cheap to fake: anyone can make a thousand wallets that all pay one seller. So a buyer
counts only as far as it also spent money at *other* well-used sellers. An attacker would have to
give that money away, once for each fake buyer.

A payee with little behind it stays near a cautious average, however good that little looks.
"""

from collections.abc import Iterator
from dataclasses import dataclass

CAREFUL_MONEY = 1.0
"""A buyer counts in full once it spent this many USDC at other well-used sellers."""
WELL_USED = 10
"""A seller with this many buyers is well used."""
FULL_AGE_DAYS = 30.0
"""Buyers count in full once the payee is this old."""
GOOD, BAD = 1.0, 2.0
"""Where every payee starts: as if one thing went well and two went wrong."""
COMPLAINT = 3.0
"""One complaint from an agent of the same owner weighs as much as three good buyers."""
FEWEST_OWNERS = 5
"""Other owners count only if there are this many, so that nobody can tell who they are."""


@dataclass(frozen=True, slots=True)
class PublicFacts:
    """What the public blockchain shows about a payee."""

    age_days: float
    buyers: int
    careful_buyers: float
    """Buyers, each counted by the money it spent at other well-used sellers. One that never came
    back counts half."""
    same_price_share: float
    """The share of payments at its most common price."""


@dataclass(frozen=True, slots=True)
class Trust:
    """A score and what it is based on."""

    score: int
    because: tuple[str, ...]


def trust_in(facts: PublicFacts | None, *, other_owners: int = 0, complaints: int = 0) -> Trust:
    """Score a payee."""
    owners = other_owners if other_owners >= FEWEST_OWNERS else 0
    good = GOOD + owners + (_worth(facts) if facts else 0)
    bad = BAD + COMPLAINT * complaints
    return Trust(round(100 * good / (good + bad)), tuple(_why(facts, owners, complaints)))


def _worth(facts: PublicFacts) -> float:
    age = min(1.0, max(0.0, facts.age_days / FULL_AGE_DAYS))
    # Many sellers charge by use, so changing prices cost only a little.
    return facts.careful_buyers * age * (0.8 + 0.2 * facts.same_price_share)


def _why(facts: PublicFacts | None, owners: int, complaints: int) -> Iterator[str]:
    if complaints:
        times = "once" if complaints == 1 else f"{complaints} times"
        yield f"Your agents complained about it {times}."
    if owners:
        yield f"{owners} other owners pay it."
    if facts:
        careful = round(facts.careful_buyers)
        days = max(1, round(facts.age_days))
        yield f"The public blockchain shows it for {days} day{'s' * (days > 1)}."
        yield (
            f"It had {facts.buyers} buyer{'s' * (facts.buyers != 1)}. We count {careful} of them,"
            " because the others hardly spent money elsewhere or never came back."
        )
    elif not owners:
        yield "We know nothing about it yet."


def cost_to_fake(score: int) -> float:
    """Return the least money, in USDC, that an attacker must give away to reach a score."""
    wanted = score / 100
    if wanted >= 1:
        raise ValueError("nobody can reach 100")
    needed = (wanted * BAD) / (1 - wanted) - GOOD
    return max(0.0, needed) * CAREFUL_MONEY
