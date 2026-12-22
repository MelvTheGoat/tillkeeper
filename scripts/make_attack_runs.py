"""Pick simulated attacks for the website, with every answer: results/attack_runs.json.

It takes about 20 minutes on 4 cores.
"""

import json
from pathlib import Path

from tillkeeper_research import attack_runs, training
from tillkeeper_research.attack_runs import SIZES, Notes
from tillkeeper_research.helpers import helpers
from tillkeeper_research.sim.attacks import ATTACKS
from tillkeeper_research.sim.run import simulate
from tillkeeper_research.sim.settings import read_settings

ROOT = Path(__file__).parent.parent
RESULTS = ROOT / "results/attack_runs.json"
TEST_ON = (11, 12, 13, 14)
"""Worlds that no model has seen, the same ones as in results/money.json."""


def one(job: tuple[int, int]) -> Notes:
    """Replay one world with payments of one size."""
    size, seed = job
    settings = read_settings(ROOT / "results/payments.json")
    world = simulate(seed, settings, agents=training.AGENTS, days=training.DAYS)
    return attack_runs.replay(seed, world, size)


def main() -> None:
    """Replay every world, then pick."""
    jobs = [(size, seed) for size in SIZES for seed in TEST_ON]
    with helpers() as pool:
        notes = list(pool.map(one, jobs))
    picked = {
        name: attack_runs.pick([n for n in notes if n.size == size]) for size, name in SIZES.items()
    }
    lines = [
        json.dumps({"id": kind, "says": says, "sizes": {s: picked[s][kind] for s in picked}})
        for kind, says in ATTACKS.items()
    ]
    # One attack on each line, so that a change is easy to see.
    RESULTS.write_text("[\n" + ",\n".join(lines) + "\n]\n")


if __name__ == "__main__":
    main()
