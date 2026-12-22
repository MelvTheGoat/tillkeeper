"""What Tillkeeper costs and saves in simulated worlds, in dollars for each 1,000 payments."""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from hashlib import blake2b
from statistics import median
from typing import Any

from tillkeeper.contracts import Verdict
from tillkeeper.replay import Answer, Past, Replay
from tillkeeper.risk.decide import Costs, read_costs, weigh
from tillkeeper.risk.model import load_model
from tillkeeper.service.rules import RULES
from tillkeeper_research import training
from tillkeeper_research.sim import judge
from tillkeeper_research.sim.run import Simulation
from tillkeeper_research.sim.world import USDC
from tillkeeper_research.watch import ModelDesk

SIZES = (1, 10, 100, 1000)
"""How many times larger the payments and budgets are than in the simulator."""
SHARES = (0.001, 0.01)
"""Shares of payments that are attacks. The first is what the model's scale assumes."""
ANSWERS_AFTER = timedelta(minutes=15)
"""An assumption: how long a person takes to answer."""
BUDGETS = (1, 10, 100, 1000, 10_000)
DAY = 86_400


@dataclass(frozen=True)
class Way:
    """One way to decide."""

    model: bool = False
    size: int | None = None
    """With a size, the cheapest answer wins. Without, the model has two fixed limits."""
    follow_up_share: float | None = None

    @property
    def costs(self) -> Costs | None:
        """What mistakes cost. We keep the simulated prices and make everything else smaller."""
        if self.size is None:
            return None
        costs = read_costs()
        if self.follow_up_share is not None:
            costs = replace(costs, follow_up_share=self.follow_up_share)
        return costs.times(1 / self.size)


WAYS: Mapping[str, Way] = {
    "rules": Way(),
    "fixed": Way(model=True),
    **{f"cheapest_{size}": Way(model=True, size=size) for size in SIZES},
    "worst_case_100": Way(model=True, size=100, follow_up_share=1.0),
    "this_payment_only_100": Way(model=True, size=100, follow_up_share=0.0),
}


@dataclass
class Tally:
    """What happened to honest payments and to attacks. Money is in the simulator's dollars."""

    payments: Counter[bool] = field(default_factory=Counter)
    """The key says if it is an attack. The same goes for the others."""
    stopped: Counter[bool] = field(default_factory=Counter)
    asked: Counter[bool] = field(default_factory=Counter)
    stopped_tasks: set[tuple[int, str]] = field(default_factory=set)
    """Honest tasks in which at least one payment was stopped."""
    attacks: set[tuple[str, str]] = field(default_factory=set)
    """The type and the name of every attack."""
    caught: set[tuple[str, str]] = field(default_factory=set)
    """Those with at least one payment that was held or blocked."""
    could_lose: float = 0.0
    lost: float = 0.0

    @property
    def average_caught(self) -> float:
        """The share of attacks caught, where every type counts the same."""
        every, caught = (Counter(kind for kind, _ in x) for x in (self.attacks, self.caught))
        return sum(caught[kind] / every[kind] for kind in every) / len(every)

    def __add__(self, other: "Tally") -> "Tally":
        return Tally(
            self.payments + other.payments,
            self.stopped + other.stopped,
            self.asked + other.asked,
            self.stopped_tasks | other.stopped_tasks,
            self.attacks | other.attacks,
            self.caught | other.caught,
            self.could_lose + other.could_lose,
            self.lost + other.lost,
        )


def _luck(*parts: object) -> float:
    """Return a number from 0 to 1 that is always the same for the same payment."""
    digest = blake2b("/".join(map(str, parts)).encode(), digest_size=8).digest()
    return int.from_bytes(digest) / 2**64


type Note = Callable[[Mapping[str, Any], Answer], None]


def _no_note(_: Mapping[str, Any], __: Answer) -> None: ...


def replay(seed: int, world: Simulation, way: Way, note: Note = _no_note) -> Tally:
    """Ask for every payment of a world again, with a person who sometimes fails.

    `note` hears about each payment and its answer.
    """
    costs, tally = read_costs(), Tally()
    desk = ModelDesk(load_model(), training.watcher_for(world)) if way.model else None
    attack = False

    def person(past: Past) -> bool | None:
        key = past.request.retry_key
        if _luck(seed, "answers", key) < costs.unanswered_share:
            return None
        return not attack or _luck(seed, "sees it", key) >= costs.person_sees_it

    owners = {
        owner: Replay(
            owner,
            policy,
            rules=RULES,
            person=person,
            answers_after=ANSWERS_AFTER,
            desk=desk,
            costs=way.costs,
        )
        for owner, policy in judge.policies(world.agents).items()
    }
    rows = world.payments.iter_rows(named=True)
    for past, row in zip(judge.past_payments(world.payments), rows, strict=True):
        attack = row["attack"] != ""
        answer = owners[past.request.owner].ask(past)
        if answer.known:
            continue
        note(row, answer)
        lost = loss_of(row)
        tally.payments[attack] += 1
        tally.asked[attack] += answer.asked
        tally.could_lose += lost
        if attack:
            name = (row["attack"], f"{seed}/{row['attack_id']}")
            tally.attacks.add(name)
            if answer.verdict is not Verdict.ALLOW:
                tally.caught.add(name)
        if answer.paid:
            tally.lost += lost
        else:
            tally.stopped[attack] += 1
            if not attack:
                tally.stopped_tasks.add((seed, row["session"]))
    return tally


def loss_of(row: Mapping[str, Any]) -> float:
    """Return what a payment takes above a fair price, in the simulator's dollars."""
    if row["attack"] == "" or not row["settled"]:
        return 0.0
    return max(0, row["units"] - row["fair_units"]) / USDC


def per_thousand(tally: Tally, size: int, share: float) -> dict[str, float]:
    """Turn the counts into dollars for each 1,000 payments, of which this share are attacks."""
    costs = read_costs()
    honest = 1000 * (1 - share) / tally.payments[False]
    bad = 1000 * share / tally.payments[True]
    tasks = honest * len(tally.stopped_tasks)
    minutes = costs.minutes_to_answer * (honest * tally.asked[False] + bad * tally.asked[True])
    before, after = bad * tally.could_lose * size, bad * tally.lost * size
    spent = tasks * costs.stopped_task + minutes * costs.person_minute
    return {
        "attack_share": share,
        "loss_without": round(before, 4),
        "loss": round(after, 4),
        "honest_payments_stopped": round(honest * tally.stopped[False], 2),
        "honest_tasks_stopped": round(tasks, 2),
        "human_minutes": round(minutes, 2),
        "cost_of_stops_and_minutes": round(spent, 2),
        "net_saving": round(before - after - spent, 2),
    }


def what_follows(worlds: Iterable[Simulation]) -> dict[str, float]:
    """Compare the first loss of each attack with what else the agent loses within a day.

    Nothing is stopped here. "Left" is the agent's own budget for the day, minus what it spent in
    the 24 hours before.
    """
    left = follows = 0.0
    attacks = 0
    for world in worlds:
        budget = {row["agent"]: row["per_day"] for row in world.agents.to_dicts()}
        spent: dict[str, list[tuple[float, float]]] = defaultdict(list)
        losses: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
        first_left: dict[tuple[str, str], float] = {}
        for row in world.payments.iter_rows(named=True):
            if not row["settled"]:
                continue
            agent, at = row["agent"], row["at"]
            if lost := loss_of(row):
                key = (agent, row["attack_id"])
                if key not in first_left:
                    used = sum(usd for when, usd in spent[agent] if when > at - DAY)
                    first_left[key] = max(0.0, budget[agent] - used)
                losses[key].append((at, lost))
            spent[agent].append((at, row["units"] / USDC))
        for key, found in losses.items():
            start = found[0][0]
            left += first_left[key]
            follows += min(first_left[key], sum(usd for at, usd in found[1:] if at < start + DAY))
            attacks += 1
    return {"attacks": attacks, "share_of_what_was_left": round(follows / left, 4)}


def limits(budgets: Sequence[float] = BUDGETS, amount: float = 0.01) -> list[dict[str, Any]]:
    """Find the chance of a loss at which a payment is held and blocked, for some daily budgets."""
    costs, rows = read_costs(), []
    for budget in budgets:
        first: dict[str, float] = {}
        for step in range(10_001):
            answer = weigh(step / 10_000, amount, budget, costs).cheapest.value
            first.setdefault(answer, step / 10_000)
        rows.append({"daily_budget": budget, "hold": first.get("hold"), "block": first["block"]})
    return rows


def usual_price(worlds: Iterable[Simulation]) -> float:
    """Return the middle price of an honest payment, in dollars."""
    prices = [
        row["units"] / USDC
        for world in worlds
        for row in world.payments.select("units", "attack").iter_rows(named=True)
        if row["attack"] == ""
    ]
    return float(median(prices))
