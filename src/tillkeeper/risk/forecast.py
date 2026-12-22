"""What an agent will probably spend in the next hour, day and 30 days, and when a budget runs out.

The method is simple on purpose. We make many possible futures. Each day of a future is a real past
day of the same agent, picked at random, and newer days are picked more often. The forecast is what
most of these futures have in common. So it needs no assumption about how an agent spends: busy
days, quiet days and working hours are all in its past.
"""

import math
import random
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import accumulate
from operator import sub

type Hours = Sequence[float]
"""The money spent in each hour, oldest first. The last hour ends now."""

DAY = 24
MONTH = 30 * DAY
FUTURES = 400
SOON, LATER = 7, 30
"""A day this many days ago is picked half as often as today: for the next day, and after that."""
DRIFT = 0.5
"""Habits change. In 30 days, the usual spending moves by about this much, up or down (as a
logarithm). We chose it so that the real value lands inside the range as often as we say."""
ENOUGH_DAYS = 14
"""A newer agent borrows the missing days from other agents of the same owner."""
NEW = 1.2
"""How little the first day says about the usual level, as a logarithm. It shrinks with the square
root of the days."""
OWN_LEVEL = 0.2
"""After this many days, an agent's own spending says as much as that of the other agents."""
SAME_STATE = 4.0
"""An hour counts this much more if the hour before it was also busy, or also quiet, like now."""
_NEAR = {0: 1.0, 1: 0.5, 2: 0.2}
"""How much an hour counts that is this many hours away on the clock. All others count a little."""


@dataclass(frozen=True, slots=True)
class Range:
    """In 8 of 10 futures the spending is between `low` and `high`."""

    low: float
    middle: float
    high: float


@dataclass(frozen=True, slots=True)
class RunOut:
    """How likely a budget is to run out, as a share of the futures."""

    hour: float
    day: float
    month: float
    likely_after: int | None
    """Hours until it has run out in half of the futures. Empty if that takes over 30 days."""


@dataclass(frozen=True, slots=True)
class Forecast:
    """Many possible futures of one agent, or of everything that shares one budget."""

    own_days: int
    borrowed_days: int
    futures: tuple[tuple[float, ...], ...]
    """The money spent in each of the next 720 hours, once for each future."""

    def spending(self, hours: int) -> Range:
        """Return the range for everything spent in the next hours."""
        totals = sorted(math.fsum(future[:hours]) for future in self.futures)
        at = [totals[round((len(totals) - 1) * share)] for share in (0.1, 0.5, 0.9)]
        return Range(*at)

    def run_out(self, past: Hours, window: int, limit: float) -> RunOut:
        """Say when a rolling limit is reached. `past` is what has counted towards it so far."""
        before = [0.0] * max(0, window - len(past)) + list(past[-window:])
        first = sorted(self._first_over(before, future, limit) for future in self.futures)
        hour, day, month = (bisect_right(first, h) / len(first) for h in (1, DAY, MONTH))
        half = first[(len(first) - 1) // 2]
        return RunOut(hour, day, month, None if half > MONTH else half)

    def _first_over(self, before: list[float], future: tuple[float, ...], limit: float) -> int:
        """Return the hour in which the limit is reached first, or a number after the last hour."""
        window = len(before)
        total = list(accumulate(before + list(future), initial=0.0))
        used = list(map(sub, total[window + 1 :], total[1:]))
        if max(used) <= limit:
            return MONTH + 1
        return next(hour for hour, spent in enumerate(used, 1) if spent > limit)


def make_forecast(own: Hours, others: Sequence[Hours] = (), *, seed: str = "") -> Forecast | None:
    """Make the futures, or nothing if there is too little to go on.

    `own` starts with the first payment. `others` are the other agents of the same owner. The same
    input and seed always give the same answer.
    """
    rng = random.Random(seed)  # noqa: S311 - a forecast, not a secret
    days = _days(own)
    missing = max(0, ENOUGH_DAYS - len(days))
    lent = _borrow(own, [_days(other)[-LATER:] for other in others], missing)
    if not days and not lent:
        return None
    ages = range(len(days), 0, -1)
    pool = [*days, *(day for day, _ in lent)]
    weights = [weight for _, weight in lent]
    tomorrow = rng.choices(pool, [0.5 ** (a / SOON) for a in ages] + weights, k=FUTURES)
    after = rng.choices(pool, [0.5 ** (a / LATER) for a in ages] + weights, k=FUTURES * 29)
    next_hour = _next_hours(own, rng) if len(days) > 1 else [day[0] for day in tomorrow]
    growth = [math.sqrt(day / 30) for day in range(1, 31)]
    futures = []
    for number in range(FUTURES):
        drift, unsure = rng.gauss(0, DRIFT), rng.gauss(0, NEW / math.sqrt(max(1, len(days))))
        future: list[float] = []
        picked = [tomorrow[number], *after[number * 29 : (number + 1) * 29]]
        for day, grown in zip(picked, growth, strict=True):
            factor = math.exp(drift * grown + unsure)
            future += [spent * factor for spent in day]
        future[0] = next_hour[number]
        futures.append(tuple(future))
    return Forecast(len(days), min(missing, len(lent)), tuple(futures))


def _days(hours: Hours) -> list[Hours]:
    """Cut the past into whole days that all end at this time of day. The newest is last."""
    start = len(hours) % DAY
    return [hours[at : at + DAY] for at in range(start, len(hours), DAY)]


def _borrow(
    own: Hours, others: Sequence[Sequence[Hours]], missing: int
) -> list[tuple[Hours, float]]:
    """Take days from other agents, scaled to the level of this one, to fill the missing days."""
    known = [days for days in others if any(map(any, days))]
    if not missing or not known:
        return []
    levels = [math.log(math.fsum(map(math.fsum, days)) / len(days)) for days in known]
    level = math.fsum(levels) / len(levels)
    spent, days_old = math.fsum(own), len(own) / DAY
    if spent:
        # One agent can spend a thousand times more than another. So its own level counts most,
        # even after one day. What it borrows is the rhythm: how much one day differs from the next.
        trust = days_old / (days_old + OWN_LEVEL)
        level = trust * math.log(spent / days_old) + (1 - trust) * level
    each = missing / ENOUGH_DAYS * missing / len(known)
    return [
        ([hour * math.exp(level - theirs) for hour in day], each / len(days))
        for days, theirs in zip(known, levels, strict=True)
        for day in days
    ]


def _next_hours(own: Hours, rng: random.Random) -> list[float]:
    """Pick past hours that were like the next one: same time of day, and as busy as now."""
    now = own[-1] > 0
    weights = []
    for at in range(1, len(own)):
        away = (len(own) - at) % DAY
        near = _NEAR.get(min(away, DAY - away), 0.02)
        same = SAME_STATE if (own[at - 1] > 0) == now else 1.0
        weights.append(near * same * 0.5 ** ((len(own) - at) / DAY / SOON))
    return rng.choices(own[1:], weights, k=FUTURES)
