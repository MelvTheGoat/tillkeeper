"""Training, and the gates that a new model must pass before it may replace the old one."""

import json
import math
import random
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from itertools import islice, pairwise
from pathlib import Path
from statistics import fmean

import numpy as np
import polars as pl
import pytest
from tillkeeper_research import training
from tillkeeper_research.sim import judge
from tillkeeper_research.sim.run import Simulation, simulate
from tillkeeper_research.sim.settings import Settings, read_settings
from tillkeeper_research.watch import ModelDesk

from tillkeeper.replay import Past
from tillkeeper.risk.features import FEATURES, NAMES, read_features
from tillkeeper.risk.model import load_model, read_model
from tillkeeper.service.rules import RULES

ROOT = Path(__file__).parent.parent.parent
SETTINGS = read_settings(ROOT / "results/payments.json")
AVERAGE_CAUGHT = 0.6
HONEST_DAYS_BOTHERED = 0.03
"""The gates. They are looser than the results in docs/models.md, because this world is small."""


@pytest.fixture(scope="module")
def world() -> Simulation:
    """A small world that no model learned from, with four times the usual number of attacks."""
    many = replace(SETTINGS.constants["attacks.per_agent_and_month"], value=2.0)
    settings = Settings(SETTINGS.constants | {many.name: many})
    return simulate(901, settings, agents=50, days=30)


@pytest.fixture(scope="module")
def table(world: Simulation) -> training.Table:
    looks = training.watcher_for(world).watch(judge.past_payments(world.payments))
    rows = np.array([training.see(asked) for asked in looks], dtype=np.float32)
    about = world.payments.with_columns(world=pl.lit(901), weight=pl.lit(1.0))
    return training.Table(rows, about)


@pytest.fixture(scope="module")
def live_scores(table: training.Table) -> training.Numbers:
    """What the live model says without the public chain or other owners."""
    score = load_model().forest.score
    both = [[score(row) for row in table.rows[:, v].astype(float).tolist()] for v in (2, 3)]
    return np.array(both).max(axis=0)


def test_gate_the_model_catches_enough_and_bothers_few(
    table: training.Table, live_scores: training.Numbers
) -> None:
    limit = load_model().hold_at
    runs = training.caught(table.about, live_scores, limit)
    assert fmean(kind["share"] for kind in runs.values()) >= AVERAGE_CAUGHT
    bothered = (training.by_day(table.about, live_scores) >= limit).to_numpy()
    assert bothered.mean() <= HONEST_DAYS_BOTHERED


def test_gate_the_model_adds_to_the_rules(world: Simulation) -> None:
    desk = ModelDesk(load_model(), training.watcher_for(world))
    without, together = (
        judge.summary(world.payments, judge.ask_rules(world.payments, world.agents, RULES, desk=d))
        for d in (None, desk)
    )
    assert together["average_caught"] >= without["average_caught"] + 0.2
    assert together["loss_stopped"] >= without["loss_stopped"]


def test_gate_no_single_number_gives_the_attacks_away(table: training.Table) -> None:
    """If one number alone did the work, the simulator would be too easy."""
    best: dict[tuple[str, int], float] = {}
    for n, name in enumerate(NAMES):
        for sign in (1, -1):
            score = np.nan_to_num(sign * table.rows[:, 0, n].astype(float), nan=-1e9)
            limit = training.limit_for(table.about, score, training.HOLD_BUDGET)
            runs = training.caught(table.about, score, limit)
            best[name, sign] = fmean(kind["share"] for kind in runs.values())
    strongest = max(best, key=best.__getitem__)
    assert best[strongest] < 0.5, strongest


def test_gate_more_of_a_bad_sign_never_lowers_the_score() -> None:
    """Checked on the finished model, not only asked for in training."""
    forest, rng = load_model().forest, random.Random(1)  # noqa: S311
    for _ in range(300):
        row = [rng.choice((math.nan, rng.gauss(0, 3))) for _ in NAMES]
        n = rng.choice([n for n, f in enumerate(FEATURES) if f.direction])
        row[n] = rng.gauss(0, 3)
        worse = [*row]
        worse[n] += FEATURES[n].direction * abs(rng.gauss(0, 3))
        assert forest.score(worse) >= forest.score(row), NAMES[n]


def test_the_saved_model_scores_exactly_like_the_trained_one(
    table: training.Table, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(training, "TREES", 20)
    trained = training.fit(training.samples(table))
    saved = json.loads(json.dumps(training.save(trained, "test", table)))
    model = read_model(saved)
    rows = table.rows[::17, 0].astype(float)
    theirs = trained.predict(rows, raw_score=True)
    assert [model.forest.score(row) for row in rows.tolist()] == list(np.asarray(theirs))


def test_no_code_opens_a_model_file_of_the_training_library() -> None:
    """The library has a hole there, and `make audit` leaves it out because we never do this."""
    risky = re.compile(r"model_(file|str)=|model_from_string|pred_contrib|init_model")
    folders = ("src", "scripts", "research/src", "demo", "signer/src", "clients/python/src")
    for folder in folders:
        for file in (ROOT / folder).rglob("*.py"):
            assert not risky.search(file.read_text()), file


def test_nothing_from_the_future_is_used(world: Simulation) -> None:
    """The numbers for a payment stay the same, whatever comes after it."""

    def rows(pasts: Sequence[Past]) -> list[str]:
        return [str(read_features(*asked)) for asked in training.watcher_for(world).watch(pasts)]

    pasts = list(islice(judge.past_payments(world.payments), 3000))
    changed = [
        replace(past, settled=False, reported="refunded", reported_at=past.at) for past in pasts
    ]
    assert rows(pasts[:1500]) == rows(pasts[:1500] + changed[1500:])[:1500]


def test_a_report_counts_only_from_when_it_was_made(world: Simulation) -> None:
    watcher = training.watcher_for(world)
    first = next(iter(judge.past_payments(world.payments)))
    complaint = first.at + timedelta(hours=2)
    known = []
    for hours in (0, 1, 3):
        past = replace(first, at=first.at + timedelta(hours=hours), reported=None)
        if not hours:
            past = replace(past, reported="refunded", reported_at=complaint)
        payee = watcher.look(past)[1].payees.get(first.request.payee)
        known.append(payee.bad if payee else None)
        watcher.learn(past)
    assert known == [None, 0, 1]


def test_left_out_attacks_are_not_in_the_training_rows(table: training.Table) -> None:
    kinds = set(table.about["attack"].unique()) - {""}
    some = training.samples(table, without=kinds)
    assert not some.attack.any()
    assert len(some.rows) == 4 * (~table.attack).sum()


def test_every_type_of_attack_weighs_the_same(table: training.Table) -> None:
    found = table.about.with_columns(w=pl.Series(training.weights(table.about)))
    per_kind = found.filter(pl.col("attack") != "").group_by("attack").agg(pl.col("w").sum())
    assert np.allclose(per_kind["w"], training.WEIGHT_PER_ATTACK)


def test_chances_only_go_up_and_match_what_happened() -> None:
    rng = np.random.default_rng(1)
    score = rng.normal(size=50_000)
    truth = rng.random(50_000) < 1 / (1 + np.exp(4 - 2 * score))
    points = training.rising(score, truth)
    assert all(a[0] < b[0] and a[1] <= b[1] for a, b in pairwise(points))
    scale = training.scale_for(score, truth, real_share=float(truth.mean()))
    said = training.chances(scale, score)
    assert math.isclose(said.mean(), truth.mean(), rel_tol=0.03)
    rarer = training.chances(training.scale_for(score, truth, real_share=0.001), score)
    assert rarer.mean() < said.mean() / 20
