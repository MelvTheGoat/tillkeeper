"""How well does the slow-drain test work? We measure it on simulated agents only.

The drain here is the kind that no other check can see: more purchases than needed from a seller
that the agent already knows, at the usual prices. The risk model never saw it in training.
"""

import random
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from statistics import fmean, median, pstdev
from typing import Any

import polars as pl

from tillkeeper.risk.drain import FEWEST_DAYS, LAG, find_drains
from tillkeeper.risk.model import RiskModel
from tillkeeper_research.numbers import share
from tillkeeper_research.sim import judge
from tillkeeper_research.sim.honest import new_id
from tillkeeper_research.sim.run import Simulation, simulate
from tillkeeper_research.sim.settings import Settings
from tillkeeper_research.training import watcher_for
from tillkeeper_research.watch import ModelDesk

DAY = 86400
AGENTS, DAYS = 100, 150
STARTS_AFTER = 60
"""A drain starts after this many days of an agent's normal life, on a random day."""
LASTS = 30
FEWEST_KNOWN = 5
"""An agent needs this many payments in the month before."""
WEEK = 7
WEEKS_BEFORE = 4

type Days = list[float]
type Finder = Callable[[Days, str], Iterable[int]]
"""Takes the days of an agent and its name. Returns the days on which it warns."""


def without_attacks(settings: Settings) -> Settings:
    """Return the same settings, but nobody attacks."""
    name = "attacks.per_agent_and_month"
    never = replace(settings.constants[name], value=1e-9)
    return Settings(settings.constants | {name: never})


def honest_world(seed: int, settings: Settings) -> Simulation:
    """Simulate agents that live normally for five months."""
    return simulate(seed, without_attacks(settings), agents=AGENTS, days=DAYS)


@dataclass(frozen=True)
class Drained:
    """A world in which most agents lose money slowly."""

    world: Simulation
    starts: Mapping[str, int]
    """The calendar day on which each drain starts, by agent."""


def add_drains(world: Simulation, seed: int, extra: float) -> Drained:
    """Add purchases from a known seller, for `extra` times the usual spending of a day."""
    rng = random.Random(f"{seed}/{extra}")  # noqa: S311 - a simulation, not a secret
    rows = world.payments.to_dicts()
    last = int(rows[-1]["at"] // DAY)
    by_agent: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_agent.setdefault(row["agent"], []).append(row)
    starts: dict[str, int] = {}
    added: list[dict[str, Any]] = []
    for agent, past in sorted(by_agent.items()):
        first = int(past[0]["at"] // DAY)
        latest = last - LASTS
        if latest < first + STARTS_AFTER:
            continue
        start = rng.randint(first + STARTS_AFTER, latest)
        before = [r for r in past if r["at"] < start * DAY and r["settled"]]
        recent = [r for r in before if r["at"] >= (start - 30) * DAY]
        if len(recent) < FEWEST_KNOWN:
            continue
        payee = rng.choice(recent)["payee"]
        known = [r for r in before if r["payee"] == payee]
        a_day = extra * sum(r["units"] for r in before) / (start - first)
        starts[agent] = start
        added += _purchases(rng, known, a_day, start)
    payments = pl.DataFrame(rows + added, schema=world.payments.schema).sort("at", "agent")
    return Drained(replace(world, payments=payments), starts)


def _purchases(
    rng: random.Random, known: Sequence[dict[str, Any]], a_day: float, start: int
) -> Iterable[dict[str, Any]]:
    """Repeat real purchases from this seller, at the same time of day and price."""
    purse = 0.0
    base = rng.choice(known)
    for day in range(start, start + LASTS):
        purse += a_day
        while purse >= base["units"]:
            purse -= base["units"]
            yield base | {
                "at": day * DAY + (base["at"] + rng.uniform(-1800, 1800)) % DAY,
                "retry_key": new_id(rng, "try"),
                "session": new_id(rng, "run"),
                "attack": "quiet_drain",
                "attack_id": f"{base['agent']}/{start}",
                "reported": None,
                "reported_at": None,
            }
            base = rng.choice(known)


def daily(payments: pl.DataFrame, last: int) -> dict[str, tuple[int, Days]]:
    """Return the first day of each agent, and what it spent on each day since then."""
    settled = payments.filter("settled").with_columns(day=(pl.col("at") // DAY).cast(pl.Int64))
    found: dict[str, tuple[int, Days]] = {}
    totals = settled.group_by("agent", "day").agg(usdc=pl.col("units").sum() / 1e6)
    for (agent,), rows in totals.sort("agent", "day").group_by(["agent"], maintain_order=True):
        first = rows["day"][0]
        days = [0.0] * (last - first + 1)
        for day, usdc in zip(rows["day"], rows["usdc"], strict=True):
            days[day - first] = usdc
        found[str(agent)] = (first, days)
    return found


def our_test(limit: float) -> Finder:
    """Return the test that the live service uses."""
    return lambda days, name: (found.day for found in find_drains(days, limit, name=name))


def weekly_rule(steps: float) -> Finder:
    """Warn if a week costs far more than usual, for how much this agent goes up and down.

    "Usual" is the average of the four weeks before, and `steps` counts standard deviations. This
    is what a careful person would build in a spreadsheet. It is silent for a week after each
    warning, and as long as our test for a new agent.
    """

    def find(days: Days, _name: str) -> Iterable[int]:
        silent_until = LAG + FEWEST_DAYS
        for day in range(silent_until, len(days)):
            week = days[day - WEEK + 1 : day + 1]
            before = days[max(0, day - WEEK * (WEEKS_BEFORE + 1) + 1) : day - WEEK + 1]
            room = steps * pstdev(before) * WEEK**0.5
            if day >= silent_until and sum(week) > fmean(before) * WEEK + room and any(before):
                yield day
                silent_until = day + WEEK

    return find


def false_warnings(find: Finder, honest: Mapping[str, tuple[int, Days]]) -> tuple[int, int]:
    """Return the warnings for agents that did nothing wrong, and the days that were watched."""
    warnings = sum(len(list(find(days, agent))) for agent, (_, days) in honest.items())
    return warnings, sum(max(0, len(days) - LAG - FEWEST_DAYS) for _, days in honest.values())


def same_rate_rule(honest: Mapping[str, tuple[int, Days]], most: int) -> float:
    """Find the lowest limit for the weekly rule that gives at most this many false warnings.

    We choose it on the same days that we test it on, which helps the rule a little.
    """
    low, high = 0.0, 100.0
    for _ in range(20):
        middle = (low + high) / 2
        if false_warnings(weekly_rule(middle), honest)[0] <= most:
            high = middle
        else:
            low = middle
    return high


def found_after(
    find: Finder, spent: Mapping[str, tuple[int, Days]], starts: Mapping[str, int]
) -> dict[str, Any]:
    """Say how many drains lead to a warning, how fast, and what is gone by then."""
    waits, gone = [], []
    for agent, start in starts.items():
        first, days = spent[agent]
        begin = start - first
        end = begin + LASTS
        warned = next((d for d in find(days[:end], agent) if d >= begin), None)
        if warned is None:
            continue
        waits.append(warned - begin + 1)
        usual = fmean(days[:begin])
        gone.append((sum(days[begin : warned + 1]) / usual - waits[-1]) if usual else 0.0)
    return {
        "found": share(len(waits), len(starts)),
        "middle_days": median(waits) if waits else None,
        "usual_days_of_money_gone": round(median(gone), 1) if gone else None,
    }


def stopped_by_model(drained: Drained, model: RiskModel) -> dict[str, Any]:
    """Say how much of the extra money the live check would hold or block, without any warning."""
    desk = ModelDesk(model, watcher_for(drained.world), outside=False)
    counts = {True: [0, 0], False: [0, 0]}
    for row, past in zip(
        drained.world.payments.iter_rows(named=True),
        judge.past_payments(drained.world.payments),
        strict=True,
    ):
        risk = desk.judge(past)
        desk.learn(past)
        agent = row["agent"]
        if agent not in drained.starts:
            continue
        since = row["at"] // DAY - drained.starts[agent]
        if 0 <= since < LASTS:
            count = counts[row["attack"] != ""]
            count[0] += risk.verdict != "allow"
            count[1] += 1
    return {
        "extra_payments_stopped": share(*counts[True]),
        "honest_payments_stopped": share(*counts[False]),
    }


def over_daily_limit(
    drained: Drained, spent: Mapping[str, tuple[int, Days]]
) -> dict[str, float | int]:
    """Say how many agents ever go over the limit that their owner set for a day."""
    limits = dict(drained.world.agents.select("agent", "per_day").iter_rows())
    over = 0
    for agent, start in drained.starts.items():
        first, days = spent[agent]
        over += any(day > limits[agent] for day in days[start - first :][:LASTS])
    return share(over, len(drained.starts))
