"""Work out what Tillkeeper costs and saves in simulated worlds: results/money.json, docs/holds.md.

It takes about an hour on 4 cores.
"""

import json
from functools import reduce
from operator import add
from pathlib import Path
from typing import Any

from tillkeeper_research import money, training
from tillkeeper_research.helpers import helpers
from tillkeeper_research.money import SHARES, SIZES, WAYS, Tally
from tillkeeper_research.report import write_pages
from tillkeeper_research.sim.run import Simulation, simulate
from tillkeeper_research.sim.settings import read_settings

ROOT = Path(__file__).parent.parent
RESULTS = ROOT / "results/money.json"
TEST_ON = (11, 12, 13, 14)
"""Worlds that no model has seen: the same ones as in results/models.json. No setting comes from
them. How much follows a loss is measured on other worlds."""


def build(seed: int) -> Simulation:
    """Simulate one world."""
    settings = read_settings(ROOT / "results/payments.json")
    return simulate(seed, settings, agents=training.AGENTS, days=training.DAYS)


def one(job: tuple[str, int]) -> Tally:
    """Replay one world in one way."""
    name, seed = job
    return money.replay(seed, build(seed), WAYS[name])


def main() -> None:
    jobs = [(name, seed) for name in WAYS for seed in TEST_ON]
    with helpers() as pool:
        done = list(zip(jobs, pool.map(one, jobs), strict=True))
    tallies = {n: reduce(add, (tally for (name, _), tally in done if name == n)) for n in WAYS}
    ways: dict[str, Any] = {}
    for name, tally in tallies.items():
        size = WAYS[name].size
        ways[name] = {
            "average_caught": round(tally.average_caught, 4),
            "loss_stopped": round(1 - tally.lost / tally.could_lose, 4),
            "sizes": {
                str(s): [money.per_thousand(tally, s, share) for share in SHARES]
                for s in ((size,) if size else SIZES)
            },
        }
        print(name, json.dumps(ways[name]))
    counts = tallies["rules"].payments
    set_on = [build(seed) for seed in training.SET_ON]
    results = {
        "worlds": len(TEST_ON),
        "honest_payments": counts[False],
        "attack_payments": counts[True],
        "dollars_per_honest_payment": round(money.usual_price(map(build, TEST_ON)), 4),
        "what_follows": {
            **money.what_follows(set_on),
            "by_world": [money.what_follows([w])["share_of_what_was_left"] for w in set_on],
        },
        "limits": money.limits(),
        "ways": ways,
    }
    RESULTS.write_text(json.dumps(results, indent=2) + "\n")
    write_pages(ROOT)


if __name__ == "__main__":
    main()
