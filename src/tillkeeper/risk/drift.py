"""See if payments look different from before.

We compare how the values of one number are spread over ten equal groups of the past. The measure is
the population stability index (PSI): zero if nothing changed, and higher the more it did. Many
banks look closer above 0.1 and act above 0.25. These are rules of thumb, not laws.
"""

import math
from bisect import bisect_left
from collections.abc import Sequence

GROUPS = 10
SMALLEST_SHARE = 1e-3
"""An empty group counts as this much. Otherwise one new value could make the result endless."""
FEWEST = 200
"""With fewer payments on either side, chance alone moves the result too much."""


def drift(before: Sequence[float], now: Sequence[float]) -> float | None:
    """Return how much the values changed. Nothing, if there are too few to tell."""
    if min(len(before), len(now)) < FEWEST:
        return None
    known = sorted(value for value in before if not math.isnan(value))
    edges = sorted({known[len(known) * n // GROUPS] for n in range(1, GROUPS)}) if known else []
    old, new = (_shares(values, edges) for values in (before, now))
    return sum((b - a) * math.log(b / a) for a, b in zip(old, new, strict=True))


def _shares(values: Sequence[float], edges: Sequence[float]) -> list[float]:
    """Return the share of values in each group. Unknown values have a group of their own."""
    counts = [0] * (len(edges) + 2)
    for value in values:
        counts[-1 if math.isnan(value) else bisect_left(edges, value)] += 1
    return [max(count / len(values), SMALLEST_SHARE) for count in counts]
