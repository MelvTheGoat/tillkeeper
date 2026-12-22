"""The risk of one payment: a chance, an answer and reasons.

The trust rule lives here. Each payment is scored twice: once as the agent describes it, and once
without anything that is only somebody's word. The higher score counts. So a claim can raise the
risk, but nothing that an agent, a seller or a web page says can bring it below the score that the
plain facts give.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from tillkeeper.contracts import PaymentRequest, Reason, Verdict
from tillkeeper.risk.explain import explain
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

    def judge(self, request: PaymentRequest, memory: AgentMemory, around: Around) -> Risk:
        """Return the risk, an answer and the reasons for it."""
        score, seen, row = max(self._both(request, memory, around), key=lambda found: found[0])
        chance = self.scale.chance(score)
        if score < self.hold_at:
            return Risk(chance)
        reasons = explain(seen, memory, around, row, self.forest.parts(row))
        verdict = Verdict.BLOCK if score >= self.block_at else Verdict.HOLD
        return Risk(chance, verdict, reasons)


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
