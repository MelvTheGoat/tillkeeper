"""Measure how fast the model learns new attacks, and what a liar can do: results/learning.json.

It takes about an hour and a half on 4 cores. Each answer is kept in data/learning, so a run that
was stopped goes on where it was. Name parts to run only those.
"""

import argparse
import json
from collections.abc import Callable
from functools import cache
from itertools import permutations
from pathlib import Path
from typing import Any

import polars as pl
from tillkeeper_research import noticed, retrain, training
from tillkeeper_research.noticed import Tables
from tillkeeper_research.report import write_pages
from tillkeeper_research.sim.settings import read_settings

ROOT = Path(__file__).parent.parent
RESULTS = ROOT / "results/learning.json"
KEPT = ROOT / "data/learning"
WORLDS = ROOT / "data/training"
SETTINGS = read_settings(ROOT / "results/payments.json")
TEST_ON = (11, 12, 13, 14)
KINDS = ("runaway_agent", "swapped_payee", "creeping_price", "overcharge", "fake_seller")
"""The types that the model catches least if it never saw them, from results/models.json."""
NOTICED = (0, 1, 3, 10, 30)
"""The last one means nearly all: some types have fewer than 30 attacks in these worlds."""
REPEATS = 2
"""Each time, people notice other attacks."""
TRY_WEIGHTS = (50.0, 150.0, 450.0)
LIES = 30


@cache
def tables() -> Tables:
    """Simulate all worlds, or take them from an earlier run."""
    return Tables(
        train=retrain.worlds(training.TRAIN_ON, SETTINGS, WORLDS, to_train=True),
        live=retrain.worlds(noticed.LIVE, SETTINGS, WORLDS),
        set_on=retrain.worlds(training.SET_ON, SETTINGS, WORLDS),
        test_on=retrain.worlds(TEST_ON, SETTINGS, WORLDS),
    )


def kept(name: str, work: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Do the work, or read what it gave the last time."""
    file = KEPT / f"{name}.json"
    if not file.exists():
        KEPT.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(work()))
        print(name, file.read_text(), flush=True)
    found: dict[str, Any] = json.loads(file.read_text())
    return found


def weights() -> list[dict[str, Any]]:
    """Try how much a lesson should count, on the worlds that also set the limits."""
    usual, rows = retrain.WEIGHT_PER_LESSON, []
    for weight in TRY_WEIGHTS:
        retrain.WEIGHT_PER_LESSON = weight
        found = [
            kept(
                f"weight-{weight:g}-{kind}",
                lambda kind=kind: noticed.try_out(  # type: ignore[misc]
                    tables(),
                    kind,
                    noticed.notice(tables().live, kind, 10, seed=0),
                    on=tables().set_on,
                    without=[kind],
                ),
            )
            for kind in KINDS[:3]
        ]
        rows.append(
            {
                "weight": weight,
                "this_type": round(sum(f["this_type"]["share"] for f in found) / len(found), 4),
                "other_types": round(sum(f["other_types"] for f in found) / len(found), 4),
            }
        )
    retrain.WEIGHT_PER_LESSON = usual
    return rows


def new_attacks() -> dict[str, list[dict[str, Any]]]:
    """Leave out a type, let people notice some attacks, and count what is caught then."""
    found: dict[str, list[dict[str, Any]]] = {}
    for kind in KINDS:
        for count in NOTICED:
            tries = [
                kept(
                    f"new-{kind}-{count}-{seed}",
                    lambda kind=kind, count=count, seed=seed: noticed.try_out(  # type: ignore[misc]
                        tables(),
                        kind,
                        noticed.notice(tables().live, kind, count, seed=seed),
                        on=tables().test_on,
                        without=[kind],
                    ),
                )
                for seed in range(REPEATS if count else 1)
            ]
            shares = [one["this_type"]["share"] for one in tries]
            really = noticed.notice(tables().live, kind, count, seed=0)
            found.setdefault(kind, []).append(
                {
                    "noticed": sum(one.picked_with is None for one in really),
                    "caught": round(sum(shares) / len(shares), 4),
                    "each": shares,
                    "of": tries[0]["this_type"]["of"],
                    "other_types": round(sum(t["other_types"] for t in tries) / len(tries), 4),
                    "honest_days_bothered": max(t["honest_days_bothered"] for t in tries),
                }
            )
    return found


type Caught = dict[str, dict[str, float]]


def told(kind: str, *, lies: bool) -> tuple[int, dict[str, Caught]]:
    """Train after one owner called attacks of this type fine. Without lies, only the rest is told.

    Returns the number of lies, and what the model catches on two sets of worlds: the ones for our
    results, and the ones that decide if a new model is good enough.
    """
    lessons = noticed.notice(tables().live, kind, LIES, seed=0, says=True)
    false = [noticed.by_one_owner(one) for one in lessons if one.picked_with is None]
    true = [one for one in lessons if one.picked_with is not None]
    gate = retrain.worlds(retrain.GATE_ON, SETTINGS, WORLDS)
    test, deciding = noticed.each_type(
        tables(), true + (false if lies else []), (tables().test_on, gate)
    )
    return len(false), {"test": test, "gate": deciding}


def liar() -> dict[str, Any]:
    """Let one owner call attacks fine that the model knows. What does it forget?

    We also count how often the tests for a new model would stop it, against each of the models that
    were told only the truth. Some of those would be stopped too, by chance.
    """
    honest, fooled = (
        {
            kind: kept(
                f"liar-{kind}-{name}",
                lambda kind=kind, lies=lies: dict(  # type: ignore[misc]
                    zip(("lies", "caught"), told(kind, lies=lies), strict=True)
                ),
            )
            for kind in KINDS
        }
        for name, lies in (("before", False), ("after", True))
    )
    old = [one["caught"]["gate"] for one in honest.values()]
    pairs = list(permutations(old, 2))
    return {
        "types": [
            {
                "type": kind,
                "lies": fooled[kind]["lies"],
                "before": honest[kind]["caught"]["test"][kind],
                "after": fooled[kind]["caught"]["test"][kind],
                "stopped": sum(retrain.forgets(one, fooled[kind]["caught"]["gate"]) for one in old),
                "of": len(old),
            }
            for kind in KINDS
        ],
        "without_lies": {"stopped": sum(retrain.forgets(a, b) for a, b in pairs), "of": len(pairs)},
    }


def runs_to_train_on() -> dict[str, int]:
    """Count the simulated attacks of each type in the worlds that we train on."""
    bad = tables().train.about.filter(pl.col("attack") != "")
    runs = bad.group_by("attack").agg(pl.struct("world", "attack_id").n_unique().alias("runs"))
    return dict(sorted(runs.iter_rows()))


PARTS: dict[str, Callable[[], Any]] = {
    "runs_to_train_on": runs_to_train_on,
    "weights": weights,
    "new_attacks": new_attacks,
    "liar": liar,
}


def main() -> None:
    """Run the parts and write the results."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parts", nargs="*", choices=[*PARTS, []])
    names = parser.parse_args().parts or list(PARTS)
    results = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
    results |= {name: PARTS[name]() for name in names}
    RESULTS.write_text(json.dumps(results, indent=2) + "\n")
    write_pages(ROOT)


if __name__ == "__main__":
    main()
