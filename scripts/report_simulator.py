"""Run the simulator and write what it holds: results/simulator.json and docs/simulator.md.

It takes about half a minute. The same seeds always give the same numbers.
"""

import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import polars as pl
from tillkeeper_research.report import write_pages
from tillkeeper_research.sim import check
from tillkeeper_research.sim.run import simulate
from tillkeeper_research.sim.settings import read_settings

ROOT = Path(__file__).parent.parent
SEEDS = (1, 2, 3, 4)
AGENTS = 300
DAYS = 60


def run(seed: int) -> pl.DataFrame:
    """Run one world. Names repeat between worlds, so the seed goes in front."""
    settings = read_settings(ROOT / "results/payments.json")
    payments = simulate(seed, settings, agents=AGENTS, days=DAYS).payments
    return payments.with_columns(agent=pl.format("{}/{}", pl.lit(seed), "agent"))


def main() -> None:
    with ProcessPoolExecutor(2) as pool:
        payments = pl.concat(pool.map(run, SEEDS))
    results = {
        "worlds": len(SEEDS),
        "agents": AGENTS * len(SEEDS),
        "days": DAYS,
        "payments": len(payments),
        "spreads": check.spreads(payments),
        "attacks": check.attack_table(payments),
        "cases": check.case_table(payments),
        "giveaways": check.giveaway_table(payments),
    }
    (ROOT / "results/simulator.json").write_text(json.dumps(results, indent=2) + "\n")
    write_pages(ROOT)
    print(json.dumps({k: v for k, v in results.items() if k != "spreads"}, indent=1))


if __name__ == "__main__":
    main()
