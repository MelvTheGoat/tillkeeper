"""Run a trained set of decision trees that was saved as plain JSON.

Training needs a large library. Using the result does not: each tree is a list of questions such as
"is the amount above 3?", and every answer leads to the next question or to a number. The numbers of
all trees are added up. Reading a file here can never run code, and a broken file is refused.
"""

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any

FORMAT = 1
MOST_NODES = 200_000

type Node = tuple[int, float, Any, Any, bool, float]
"""A question: which number, the limit, where to go if it is not above the limit, where to go if it
is, where to go if it is unknown, and the average below this point. A plain number ends a tree."""


class BadModelError(ValueError):
    """The model file is not in the right form."""


@dataclass(frozen=True, slots=True)
class Forest:
    """A trained model that turns a row of numbers into one number. Higher is riskier."""

    names: tuple[str, ...]
    trees: tuple[Node | float, ...] = field(repr=False)

    def score(self, row: Sequence[float]) -> float:
        """Add up the answers of all trees."""
        total = 0.0
        for node in self.trees:
            while type(node) is tuple:
                value = row[node[0]]
                if value != value:  # Only "not a number" differs from itself.
                    node = node[2] if node[4] else node[3]
                else:
                    node = node[2] if value <= node[1] else node[3]
            total += node  # type: ignore[operator]
        return total

    def parts(self, row: Sequence[float]) -> list[float]:
        """Say how much each number in the row moved the score up or down."""
        moved = [0.0] * len(self.names)
        for node in self.trees:
            while type(node) is tuple:
                index, limit, low, high, unknown_low, before = node
                value = row[index]
                goes_low = unknown_low if math.isnan(value) else value <= limit
                node = low if goes_low else high
                moved[index] += (node[5] if type(node) is tuple else node) - before
        return moved


def read_forest(names: Sequence[str], trees: Sequence[Mapping[str, Any]]) -> Forest:
    """Build the trees, and check every step so that a walk always ends."""
    if sum(len(tree["feature"]) for tree in trees) > MOST_NODES:
        raise BadModelError("The model is too large")
    return Forest(tuple(names), tuple(_read_tree(tree, len(names)) for tree in trees))


def _read_tree(tree: Mapping[str, Any], width: int) -> Node | float:
    columns = [tree[k] for k in ("feature", "limit", "low", "high", "unknown_low", "value")]
    size = len(columns[0])
    if not size or any(len(column) != size for column in columns):
        raise BadModelError("The parts of a tree do not have the same length")
    built: list[Node | float] = [0.0] * size
    # Children come after their parent, so building from the end finds them ready.
    for at in range(size - 1, -1, -1):
        feature, limit, low, high, unknown_low, value = (column[at] for column in columns)
        if not math.isfinite(value) or not math.isfinite(limit):
            raise BadModelError("A tree holds something that is not a number")
        if feature == -1:
            built[at] = float(value)
            continue
        if not 0 <= feature < width or not at < low < size or not at < high < size:
            raise BadModelError("A tree points to a place that does not exist")
        built[at] = (feature, float(limit), built[low], built[high], bool(unknown_low), value)
    return built[0]


@dataclass(frozen=True, slots=True)
class Scale:
    """Turns a score into a chance. Between two known points it follows a straight line."""

    points: tuple[tuple[float, float], ...]
    """Pairs of a score and the natural logarithm of the odds. Both only go up."""

    def chance(self, score: float) -> float:
        """Return a chance between 0 and 1."""
        first, last = self.points[0], self.points[-1]
        if score <= first[0]:
            return _chance(first[1])
        for (left, low), (right, high) in pairwise(self.points):
            if score <= right:
                return _chance(low + (high - low) * (score - left) / (right - left))
        return _chance(last[1])


def _chance(log_odds: float) -> float:
    return 1 / (1 + math.exp(-log_odds))


def read_scale(points: Sequence[Sequence[float]]) -> Scale:
    """Check that a higher score never means a lower chance."""
    pairs = tuple((float(score), float(odds)) for score, odds in points)
    rising = all(a[0] < b[0] and a[1] <= b[1] for a, b in pairwise(pairs))
    if not pairs or not rising or not all(math.isfinite(x) for pair in pairs for x in pair):
        raise BadModelError("The scale does not go up")
    return Scale(pairs)


def read_file(path: Path) -> dict[str, Any]:
    """Read a model file as plain data."""
    data: dict[str, Any] = json.loads(path.read_text())
    if data.get("format") != FORMAT:
        raise BadModelError(f"{path.name} is not in format {FORMAT}")
    return data
