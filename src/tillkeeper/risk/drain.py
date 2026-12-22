"""Find money that leaks away slowly, where no single payment looks wrong.

Each finished day we ask one question: compared with earlier days of this agent, how high was the
spending? For an agent whose habits do not change, every answer is equally likely. If the answer is
"rather high" day after day, something changed. We keep score like a player who bets a little on
"high" each day. The score grows only if days keep being higher than chance allows, and we warn
when it passes a limit. This is called a conformal test martingale (Vovk and others).

The limit is the false alarm rate. If the days of an agent are alike, a limit of 100 means that a
warning without a reason comes at most about once in 100 days.

It cannot tell a thief from honest growth: both raise the spending. So it warns a person and never
stops a payment.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from hashlib import blake2b

LAG = 14
"""The newest days are left out of the comparison, so a slow rise does not hide itself."""
WINDOW = 90
"""How many days before that we compare with."""
FEWEST_DAYS = 14
"""With fewer days to compare with, we stay silent."""
BETS = (0.5, 1.0, 1.5, 2.0)
"""How much is placed on "high", from careful to all."""
CHANGE = 0.02
"""The part of the money that moves between the bets each day, so that a poor bet can recover."""


@dataclass(frozen=True, slots=True)
class Drain:
    """A warning that an agent keeps spending more than before."""

    day: int
    """The day that led to the warning, as a position in the list."""
    since: int
    """The day on which the rise probably started."""
    usual: float
    """The average of a day before that."""
    now: float
    """The average of a day since then."""

    @property
    def extra(self) -> float:
        """Everything that was spent above the usual since the rise started."""
        return (self.now - self.usual) * (self.day - self.since + 1)


def find_drains(
    days: Sequence[float], limit: float, *, name: str = "", first: int = 0
) -> Iterator[Drain]:
    """Go through the finished days, oldest first, and yield each warning.

    `name` and `first`, the number of the first day in the calendar, only make the random numbers
    for equal days repeatable. So the answer for a day stays the same when old days are left out.
    """
    fresh = [1 / len(BETS)] * len(BETS)
    held, since = fresh, 0
    for day, spent in enumerate(days):
        earlier = days[max(0, day - LAG - WINDOW) : max(0, day - LAG)]
        if len(earlier) < FEWEST_DAYS:
            since = day + 1
            continue
        height = _height(spent, earlier, f"{name}/{first + day}")
        money = sum(held)
        moved = [(1 - CHANGE) * part + CHANGE * money / len(BETS) for part in held]
        held = [part * (1 + bet * (height - 0.5)) for part, bet in zip(moved, BETS, strict=True)]
        money = sum(held)
        if money >= limit:
            rise = days[since : day + 1]
            before = days[max(0, since - WINDOW) : since]
            yield Drain(day, since, sum(before) / len(before), sum(rise) / len(rise))
        if money < 1 or money >= limit:
            # Below the start there is nothing to add up. After a warning we count from the start.
            held, since = fresh, day + 1


def _height(spent: float, earlier: Sequence[float], name: str) -> float:
    """Return how high a day is among earlier days, from 0 (the lowest) to 1 (the highest).

    Equal days, such as days without any payment, are put in a random order.
    """
    lower = sum(other < spent for other in earlier)
    equal = sum(other == spent for other in earlier) + 1
    luck = int.from_bytes(blake2b(name.encode(), digest_size=8).digest()) / 2**64
    return (lower + luck * equal) / (len(earlier) + 1)
