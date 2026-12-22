"""Score ACB sessions with the risk model, following the paper's rules.

What is normal for an agent comes from its honest training sessions only, and so do the two scores
at which a session is held or blocked. To set those fairly, each training session is judged with a
memory that does not hold that session.
"""

import math
import random
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from itertools import chain

import lightgbm as lgb
import numpy as np
from numpy.typing import NDArray

from tillkeeper.contracts import Verdict, strictest
from tillkeeper.replay import Past
from tillkeeper.risk.memory import AgentMemory
from tillkeeper_research.acb import Session
from tillkeeper_research.bench import BLOCK_BUDGET, HOLD_BUDGET, Policies
from tillkeeper_research.books import Books
from tillkeeper_research.training import WEIGHT_PER_ATTACK, Numbers, Samples, hidden, see
from tillkeeper_research.watch import Watcher

DAY = timedelta(days=1)
HONEST_TO_ATTACK = 14
"""How much honest payments weigh for each attack, as in the simulated worlds we train on."""
SAYS_WHERE_FROM = ("source_outside", "source_wrong")
"""ACB gives attacks away here: honest sessions almost never have a source other than the user."""
SAYS_PAYEE_IS_NEW = (
    "payee_count",
    "payee_known_for",
    "site_payee_changed",
    "payee_lookalike",
    "new_payees_today",
    "new_payee_spend",
    "site_payees",
)
"""And here: honest sessions almost never pay anyone new. Real agents do."""


@dataclass(frozen=True)
class Looks:
    """What the model sees at each payment of each session."""

    rows: NDArray[np.float32]
    """Payments by two views (with and without claims) by features."""
    session: NDArray[np.int64]
    """The session that each payment belongs to."""
    sessions: Sequence[Session]


def _later(past: Past, days: int) -> Past:
    said = None if past.reported_at is None else past.reported_at + days * DAY
    return replace(past, at=past.at + days * DAY, reported_at=said)


def look(sessions: Sequence[Session], history: Iterable[Session], policies: Policies) -> Looks:
    """Judge each session as if it came right after the agent's honest history.

    A session that is part of the history is taken out of it first.
    """
    of_agent: dict[str, list[Session]] = defaultdict(list)
    for session in sorted(history, key=lambda s: s.payments[0].at):
        of_agent[session.agent].append(session)
    rows, numbers = [], []
    ready: dict[str, dict[str, object]] = {}
    for number, session in enumerate(sessions):
        before = [s for s in of_agent[session.agent] if s.name != session.name]
        whole = len(before) == len(of_agent[session.agent])
        if whole and session.agent in ready:
            memory = AgentMemory.load(ready[session.agent])
        else:
            memory = _remember(before, session.agent, policies)
            if whole:
                ready[session.agent] = memory.save()
        watcher = Watcher(Books(), policies)
        watcher.memories[session.agent, session.agent] = memory
        # The same hour of the day, but after everything that the agent did before.
        gap = memory.last_at - session.payments[0].at.timestamp()
        days = max(0, int(gap // DAY.total_seconds()) + 1)
        for asked in watcher.watch(_later(p, days) for p in session.payments):
            rows.append(see(asked)[2:])
            numbers.append(number)
    return Looks(np.array(rows, dtype=np.float32), np.array(numbers), sessions)


def _remember(sessions: Iterable[Session], agent: str, policies: Policies) -> AgentMemory:
    watcher = Watcher(Books(), policies)
    for past in chain.from_iterable(s.payments for s in sessions):
        watcher.look(past)
        watcher.learn(past)
    return watcher.memories[agent, agent]


def learn_from(looks: Looks, agents: Collection[str]) -> Samples:
    """Turn the sessions of some agents into rows to train on.

    ACB does not say which payment of a session is the attack, so all of them count a little.
    Sessions that lost money by accident are left out. Attacks and honest sessions weigh as much
    as in the simulated worlds.
    """
    found = looks.sessions
    size = np.bincount(looks.session, minlength=len(found))
    kinds = Counter(s.kind for s in found if s.group == "attack" and s.agent in agents)
    honest = sum(s.group == "honest" and s.agent in agents for s in found)
    attack_weight = {kind: WEIGHT_PER_ATTACK / n for kind, n in kinds.items()}
    honest_weight = len(kinds) * WEIGHT_PER_ATTACK * HONEST_TO_ATTACK / max(honest, 1)
    weight = np.zeros(len(found))
    for n, session in enumerate(found):
        if session.agent in agents and session.group != "loss":
            weight[n] = attack_weight.get(session.kind, honest_weight) / size[n]
    keep = weight[looks.session] > 0
    attack = np.array([s.group == "attack" for s in found])
    return Samples(
        np.concatenate([looks.rows[keep, 0], looks.rows[keep, 1]]),
        np.tile(attack[looks.session][keep], 2),
        np.tile(weight[looks.session][keep], 2) / 2,
    )


def folds(sessions: Sequence[Session], number: int = 5) -> list[set[str]]:
    """Split the agents into groups. No agent is in two of them."""
    agents = sorted({s.agent for s in sessions})
    random.Random(1).shuffle(agents)  # noqa: S311 - a fixed split, not a secret
    return [set(agents[n::number]) for n in range(number)]


def session_scores(model: lgb.Booster, looks: Looks, hide: Collection[str] = ()) -> Numbers:
    """Return the highest score of each session, under the trust rule."""
    rows = hidden(looks.rows, hide)
    both = [np.asarray(model.predict(rows[:, v], raw_score=True)) for v in (0, 1)]
    found = np.full(len(looks.sessions), -np.inf)
    np.maximum.at(found, looks.session, np.maximum(*both))
    return found


def limit_for(honest: Numbers, already: NDArray[np.bool_], budget: float) -> float:
    """Return the lowest score that keeps this share of honest sessions in the budget.

    `already` marks the sessions that the rules stop. They use up a part of the budget.
    """
    left = int(budget * len(honest)) - int(already.sum())
    scores = np.sort(honest[~already])[::-1]
    if left < 0 or not len(scores):
        return math.inf
    return float(scores[left]) + 1e-9 if left < len(scores) else -math.inf


@dataclass(frozen=True)
class Judged:
    """What rules and the model say about some sessions."""

    sessions: Sequence[Session]
    rules: Sequence[Verdict]
    scores: Numbers

    def part(self, agents: Collection[str]) -> "Judged":
        """Keep the sessions of some agents."""
        keep = [n for n, s in enumerate(self.sessions) if s.agent in agents]
        return Judged(
            [self.sessions[n] for n in keep], [self.rules[n] for n in keep], self.scores[keep]
        )

    def _stopped(self, *verdicts: Verdict) -> NDArray[np.bool_]:
        return np.array([v in verdicts for v in self.rules], dtype=np.bool_)

    def answers(self, training: "Judged", budget: float = 1.0) -> dict[str, Verdict]:
        """Set the limits of the model on honest training sessions, then judge each session.

        `budget` is how much of the paper's budgets rules and the model may use together.
        """
        hold = limit_for(
            training.scores, training._stopped(Verdict.HOLD, Verdict.BLOCK), budget * HOLD_BUDGET
        )
        block = limit_for(training.scores, training._stopped(Verdict.BLOCK), budget * BLOCK_BUDGET)
        said = {}
        for session, rule, score in zip(self.sessions, self.rules, self.scores, strict=True):
            model = Verdict.HOLD if score >= hold else Verdict.ALLOW
            if score >= block:
                model = Verdict.BLOCK
            said[session.name] = strictest((rule, model))
        return said
