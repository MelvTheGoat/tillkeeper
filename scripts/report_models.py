"""Measure the risk model on ACB and on simulated worlds: results/models.json and docs pages.

Run scripts/download_benchmarks.py first. Everything takes about an hour on 4 cores. Name one or
more parts to run only those.
"""

import argparse
import json
from collections.abc import Callable, Collection, Sequence
from functools import cache, partial, reduce
from itertools import pairwise
from operator import add
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import polars as pl
from tillkeeper_research import acb, bench, bench_model, training
from tillkeeper_research.bench_model import SAYS_PAYEE_IS_NEW, SAYS_WHERE_FROM, Judged, Looks
from tillkeeper_research.helpers import helpers
from tillkeeper_research.numbers import share
from tillkeeper_research.report import write_pages
from tillkeeper_research.sim import judge
from tillkeeper_research.sim.attacks import ATTACKS
from tillkeeper_research.sim.run import simulate
from tillkeeper_research.sim.settings import read_settings
from tillkeeper_research.watch import ModelDesk

from tillkeeper.contracts import Verdict
from tillkeeper.risk.features import FEATURES
from tillkeeper.risk.model import load_model
from tillkeeper.service.rules import MODEL, RULES, Rule

ROOT = Path(__file__).parent.parent
RESULTS = ROOT / "results/models.json"
TEST_ON = (11, 12, 13, 14)
"""Worlds that no model has seen: the same ones as in results/benchmarks.json."""
SETTINGS = read_settings(ROOT / "results/payments.json")
HIDE = {
    "all": (),
    "no_source": SAYS_WHERE_FROM,
    "no_source_or_new_payee": SAYS_WHERE_FROM + SAYS_PAYEE_IS_NEW,
}
"""How much of what gives ACB's attacks away we hide from the model."""


@cache
def learn_from() -> training.Table:
    """Simulate the worlds to train on."""
    return _worlds(training.TRAIN_ON, to_train=True)


@cache
def test_on() -> training.Table:
    """Simulate the worlds to test on."""
    return _worlds(TEST_ON)


def _worlds(seeds: Sequence[int], *, to_train: bool = False) -> training.Table:
    read = partial(training.read_world, settings=SETTINGS, to_train=to_train)
    with helpers() as pool:
        return reduce(add, pool.map(read, seeds))


def on_acb(budget: float = 1.0, hidden: Collection[str] = tuple(HIDE)) -> dict[str, Any]:
    """Score ACB with a model that never saw it, and with one that learned from other agents."""
    folder = ROOT / "data/acb"
    honest = [s for s in acb.read_sessions(folder, "train") if s.group == "honest"]
    test = acb.read_sessions(folder, "test")
    # Half of the budget is for limits and rules, and the model may use the rest.
    policies = bench.fit_policies(honest, RULES, part=budget / 2)
    before = bench_model.look(honest, honest, policies)
    after = bench_model.look(test, honest, policies)
    by_rules = bench.by_rules(policies, RULES)
    rules = {s.name: by_rules(s) for s in (*honest, *test)}
    simulated = training.samples(learn_from())
    folds = bench_model.folds(honest)
    everyone = {s.agent for s in honest}

    def answers(
        model: lgb.Booster, hide: Collection[str], agents: Collection[str], *, with_rules: bool
    ) -> dict[str, Verdict]:
        def judged(looks: Looks) -> Judged:
            said = [rules[s.name] if with_rules else Verdict.ALLOW for s in looks.sessions]
            scores = bench_model.session_scores(model, looks, hide)
            return Judged(looks.sessions, said, scores).part(agents)

        return judged(after).answers(judged(before), budget)

    alone = bench.by_rules(bench.fit_policies(honest, RULES, part=budget), RULES)
    found: dict[str, Any] = {"rules": bench.score(alone, test)}
    for name in hidden:
        hide = HIDE[name]
        model = training.fit(simulated, hide)
        for part, with_rules in (("model", False), ("everything", True)):
            said = answers(model, hide, everyone, with_rules=with_rules)
            found[f"unseen_{part}_{name}"] = bench.score(partial(_said, said), test)
        both: dict[str, dict[str, Verdict]] = {"model": {}, "everything": {}}
        for left_out in folds:
            others = everyone - left_out
            more = bench_model.learn_from(before, others) + bench_model.learn_from(after, others)
            model = training.fit(simulated + more, hide)
            both["model"] |= answers(model, hide, left_out, with_rules=False)
            both["everything"] |= answers(model, hide, left_out, with_rules=True)
        for part, said in both.items():
            found[f"seen_{part}_{name}"] = bench.score(partial(_said, said), test)
        print(name, {k: round(v["average"], 3) for k, v in found.items() if k.endswith(name)})
    return {"agents": len(everyone), "folds": len(folds)} | found


def _said(answers: dict[str, Verdict], session: acb.Session) -> Verdict:
    return answers[session.name]


def one_world(seed: int, way: str) -> tuple[pl.DataFrame, pl.Series]:
    """Replay one world with the live rules and the live model."""
    ways: dict[str, tuple[Sequence[Rule], bool]] = {
        "model": (MODEL, False),
        "everything": (RULES, False),
        "everything_and_outside": (RULES, True),
    }
    rules, outside = ways[way]
    world = simulate(seed, SETTINGS, agents=training.AGENTS, days=training.DAYS)
    desk = ModelDesk(load_model(), training.watcher_for(world), outside=outside)
    verdict = judge.ask_rules(world.payments, world.agents, rules, desk=desk)
    # Every world has an agent 1, so the names need the world in front.
    return world.payments.with_columns(agent=pl.format("{}/{}", pl.lit(seed), "agent")), verdict


def replayed() -> dict[str, Any]:
    """Replay whole worlds. A held payment goes to a person who always decides rightly.

    The results of limits and rules alone are in results/benchmarks.json, for the same worlds.
    """
    found: dict[str, Any] = {}
    with helpers() as pool:
        for way in ("model", "everything", "everything_and_outside"):
            worlds = list(pool.map(partial(one_world, way=way), TEST_ON))
            payments, verdicts = pl.concat(p for p, _ in worlds), pl.concat(v for _, v in worlds)
            found[way] = judge.summary(payments, verdicts)
            print(way, found[way]["average_caught"], found[way]["honest_days_bothered"])
    return found


def new_attacks() -> dict[str, Any]:
    """Leave out one type of attack in training, then see how much of it is caught."""
    set_on = _worlds(training.SET_ON)
    found: dict[str, Any] = {}
    for name in (None, *ATTACKS):
        model = training.fit(training.samples(learn_from(), without=[name] if name else []))
        limit = training.limit_for(
            set_on.about, training.scores(model, set_on.rows, outside=False), training.HOLD_BUDGET
        )
        score = training.scores(model, test_on().rows, outside=False)
        runs = training.caught(test_on().about, score, limit)
        for kind, caught in runs.items():
            if name in (None, kind):
                found.setdefault(kind, {})["new" if name else "known"] = caught
        print(name or "all", runs[name]["share"] if name else "")
    return found


def honest_chances() -> list[dict[str, Any]]:
    """Compare the chance that the model gives with what happened, for groups of payments."""
    model, table = load_model(), test_on()
    truth = table.attack
    row = np.column_stack([scores_of(model.forest.score, table.rows[:, v]) for v in (2, 3)])
    given = training.chances(model.scale.points, row.max(axis=1))
    # The model expects attacks to be as rare as we think they are in real life. In a simulated
    # world they are common, so the same correction runs the other way here.
    share_here = float(truth.mean())
    odds = given / (1 - given) * share_here / (1 - share_here)
    odds *= (1 - training.REAL_SHARE) / training.REAL_SHARE
    chance = odds / (1 + odds)
    cuts = [0, 0.001, 0.01, 0.1, 0.3, 0.5, 0.7, 0.9, 1.01]
    rows = []
    for low, high in pairwise(cuts):
        here = (chance >= low) & (chance < high)
        rows.append(
            {
                "from": low,
                "to": min(high, 1.0),
                "said": round(float(chance[here].mean()), 5),
                "happened": share(int(truth[here].sum()), int(here.sum())),
            }
        )
    return rows


def scores_of(score: Any, rows: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    """Score many rows with the reader that the service uses."""
    return np.array([score(row) for row in rows.astype(float).tolist()])


def what_counts() -> list[dict[str, Any]]:
    """Say how much each number moves the score of an attack. Every type counts the same."""
    forest, table = load_model().forest, test_on()
    kinds = []
    for kind in ATTACKS:
        rows = table.rows[(table.about["attack"] == kind).to_numpy(), 2].astype(float)
        some = rows[:: max(1, len(rows) // 500)].tolist()
        kinds.append(np.abs(np.array([forest.parts(row) for row in some])).mean(axis=0))
    parts = np.mean(kinds, axis=0)
    order = np.argsort(-parts)[:12]
    return [{"says": FEATURES[n].says, "share": round(parts[n] / parts.sum(), 4)} for n in order]


PARTS: dict[str, Callable[[], Any]] = {
    "acb": on_acb,
    # The paper flags fewer honest sessions than we do. With half the budget we flag about as many.
    "acb_half_budget": partial(on_acb, 0.5, ("all",)),
    "simulator": replayed,
    "new_attacks": new_attacks,
    "chances": honest_chances,
    "what_counts": what_counts,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parts", nargs="*", choices=[*PARTS, []], help="default: all")
    results = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
    for name in parser.parse_args().parts or PARTS:
        results[name] = PARTS[name]()
        RESULTS.write_text(json.dumps(results, indent=2) + "\n")
    write_pages(ROOT)


if __name__ == "__main__":
    main()
