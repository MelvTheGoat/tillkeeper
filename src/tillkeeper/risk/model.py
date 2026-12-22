"""The risk of one payment: a chance, an answer and reasons.

The trust rule lives here. Each payment is scored twice: once as the agent describes it, and once
without anything that is only somebody's word. The higher score counts. So a claim can raise the
risk, but nothing that an agent, a seller or a web page says can bring it below the score that the
plain facts give.
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path
from typing import Any

from tillkeeper.contracts import PaymentRequest, Reason, Verdict
from tillkeeper.risk.explain import Covers, explain, what_it_points_at
from tillkeeper.risk.features import NAMES, read_features, without_claims
from tillkeeper.risk.memory import AgentMemory, Around
from tillkeeper.risk.trees import BadModelError, Forest, Scale, read_file, read_forest, read_scale

CURRENT = Path(__file__).with_name("payment-risk.json")


@dataclass(frozen=True, slots=True)
class Risk:
    """What the model thinks of one payment."""

    chance: float
    """The chance that this payment is a loss, from 0 to 1."""
    verdict: Verdict = Verdict.ALLOW
    reasons: tuple[Reason, ...] = ()
    """The three main reasons, if the payment is not simply allowed."""
    points_at: frozenset[Covers] = frozenset()
    """What the strongest reason is about: the payee or the agent. Both, if the plain facts and the
    agent's own words point at different things."""
    numbers: tuple[Sequence[float], ...] = field(default=(), compare=False, repr=False)
    """What the model saw: with what the agent says, and without it."""


@dataclass(frozen=True, slots=True)
class RiskModel:
    """A trained model with the scores at which it holds and blocks."""

    version: str
    forest: Forest
    scale: Scale
    hold_at: float
    block_at: float

    def score(self, request: PaymentRequest, memory: AgentMemory, around: Around) -> float:
        """Return the higher of the two scores."""
        return max(score for score, _, _ in self._both(request, memory, around))

    def _both(
        self, request: PaymentRequest, memory: AgentMemory, around: Around
    ) -> tuple[tuple[float, PaymentRequest, Sequence[float]], ...]:
        asked = (request, without_claims(request))
        rows = [(r, read_features(r, memory, around)) for r in asked]
        return tuple((self.forest.score(row), r, row) for r, row in rows)

    def judge(
        self,
        request: PaymentRequest,
        memory: AgentMemory,
        around: Around,
        choose: Callable[[float], Verdict] | None = None,
    ) -> Risk:
        """Return the risk, an answer and the reasons for it.

        `choose` turns the chance into an answer. Without it, the model's two fixed limits decide.
        """
        chance, points_at, found = 0.0, set(), Risk(0.0)
        both = self._both(request, memory, around)
        for score, seen, row in sorted(both, key=lambda x: x[0]):
            chance = self.scale.chance(score)
            verdict = choose(chance) if choose else self._by_limits(score)
            if verdict is Verdict.ALLOW:
                continue
            reasons = explain(seen, memory, around, row, self.forest.parts(row))
            points_at.add(what_it_points_at(reasons))
            found = Risk(chance, verdict, reasons)
        return replace(
            found,
            chance=chance,
            points_at=frozenset(points_at),
            numbers=tuple(row for _, _, row in both),
        )

    def chance_of(self, numbers: Sequence[Sequence[float]]) -> float:
        """Return the chance of a loss for numbers that were saved before."""
        return self.scale.chance(max(map(self.forest.score, numbers)))

    def _by_limits(self, score: float) -> Verdict:
        if score < self.hold_at:
            return Verdict.ALLOW
        return Verdict.BLOCK if score >= self.block_at else Verdict.HOLD


def read_model(data: Mapping[str, Any]) -> RiskModel:
    """Check a model file and build the model."""
    if tuple(data["features"]) != NAMES:
        raise BadModelError("This model was trained on other features")
    hold_at, block_at = float(data["hold_at"]), float(data["block_at"])
    if not math.isfinite(hold_at) or not hold_at <= block_at:
        raise BadModelError("The scores for hold and block are not in order")
    return RiskModel(
        version=str(data["version"]),
        forest=read_forest(NAMES, data["trees"]),
        scale=read_scale(data["scale"]),
        hold_at=hold_at,
        block_at=block_at,
    )


@cache
def load_model(path: Path = CURRENT) -> RiskModel:
    """Load a model file once."""
    return read_model(read_file(path))
