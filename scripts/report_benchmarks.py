"""Run limits and rules on ACB and on the simulator: results/benchmarks.json and docs pages.

Run scripts/download_benchmarks.py first. It takes about a minute.
"""

import json
from pathlib import Path
from typing import Any

import polars as pl
from tillkeeper_research import acb, bench
from tillkeeper_research.helpers import helpers
from tillkeeper_research.report import write_pages
from tillkeeper_research.sim import judge
from tillkeeper_research.sim.run import simulate
from tillkeeper_research.sim.settings import read_settings

from tillkeeper.service.rules import LIMITS, RULES

ROOT = Path(__file__).parent.parent
STEPS = {"limits": LIMITS, "rules": RULES}
SEEDS = (11, 12, 13, 14)
"""Other worlds than the ones that models train on."""
AGENTS = 150
DAYS = 60


def on_acb() -> dict[str, Any]:
    """Follow the paper: set limits on honest training sessions only, then score the test half."""
    folder = ROOT / "data/acb"
    training = [s for s in acb.read_sessions(folder, "train") if s.group == "honest"]
    test = acb.read_sessions(folder, "test")
    found: dict[str, Any] = {"training_sessions": len(training), "giveaways": acb.giveaways(test)}
    for name, rules in STEPS.items():
        policies = bench.fit_policies(training, rules)
        found[name] = bench.score(bench.by_rules(policies, rules), test)
    return found


def one_world(seed: int) -> tuple[pl.DataFrame, dict[str, pl.Series]]:
    """Simulate one world and judge every payment in it."""
    settings = read_settings(ROOT / "results/payments.json")
    world = simulate(seed, settings, agents=AGENTS, days=DAYS)
    verdicts = {n: judge.ask_rules(world.payments, world.agents, r) for n, r in STEPS.items()}
    # Every world has an agent 1, so the names need the world in front.
    return world.payments.with_columns(agent=pl.format("{}/{}", pl.lit(seed), "agent")), verdicts


def on_simulator() -> dict[str, Any]:
    """Judge payments from worlds that no model has seen."""
    with helpers() as pool:
        worlds = list(pool.map(one_world, SEEDS))
    payments = pl.concat(p for p, _ in worlds)
    steps = {n: judge.summary(payments, pl.concat(v[n] for _, v in worlds)) for n in STEPS}
    return {"worlds": len(SEEDS), "agents": AGENTS * len(SEEDS), "payments": len(payments)} | steps


def main() -> None:
    results = {"acb": on_acb(), "simulator": on_simulator()}
    (ROOT / "results/benchmarks.json").write_text(json.dumps(results, indent=2) + "\n")
    write_pages(ROOT)


if __name__ == "__main__":
    main()
