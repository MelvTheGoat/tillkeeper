"""See how much a thief gets who controls the agent and learns from each try: results/thief.json.

It takes about 20 minutes on 4 cores.
"""

import json
from itertools import product
from pathlib import Path

from tillkeeper_research import thief
from tillkeeper_research.helpers import helpers
from tillkeeper_research.thief import WAYS, Target

from tillkeeper.risk.model import load_model

RESULTS = Path(__file__).parent.parent / "results/thief.json"
THIEVES = 20
TRIES = (1, 10, 100)
type Job = tuple[str, bool, bool, int]


def one(job: Job) -> list[float]:
    """Let one thief learn."""
    way, inside, watched, seed = job
    target = Target(way, load_model(), inside=inside, watched=watched)
    return thief.learn_to_steal(target, max(TRIES), seed)


def main() -> None:
    cases = list(product(WAYS, (False, True), (False, True)))
    jobs = [(*case, seed) for case in cases for seed in range(THIEVES)]
    with helpers() as pool:
        histories = dict(zip(jobs, pool.map(one, jobs), strict=True))
    results = [
        {
            "way": way,
            "inside": inside,
            "watched": watched,
            "stolen": {
                str(n): thief.after(
                    [histories[way, inside, watched, seed] for seed in range(THIEVES)], n
                )
                for n in TRIES
            },
        }
        for way, inside, watched in cases
    ]
    for line in results:
        print(json.dumps(line))
    about = {"thieves": THIEVES, "dollars_per_day": 10, "cases": results}
    RESULTS.write_text(json.dumps(about, indent=2) + "\n")


if __name__ == "__main__":
    main()
