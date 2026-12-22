"""Learning from real payments: the same numbers as live, fair weights, gates that can say no."""

import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from tillkeeper_research import retrain, training
from tillkeeper_research.sim import judge
from tillkeeper_research.sim.run import simulate
from tillkeeper_research.sim.settings import Settings, read_settings

from tillkeeper.risk.features import NAMES
from tillkeeper.risk.model import CURRENT, load_model
from tillkeeper.risk.outcomes import Source, Truth
from tillkeeper.service.lessons import Lesson, Seen

ROOT = Path(__file__).parent.parent.parent
SETTINGS = read_settings(ROOT / "results/payments.json")
NOW = datetime(2026, 12, 22, tzinfo=UTC)
NOTHING = ((0.0,) * len(NAMES),) * 2
FULL = retrain.WEIGHT_PER_LESSON


@pytest.fixture(scope="module")
def table() -> training.Table:
    """A small world with many attacks, that the live model has not seen."""
    many = replace(SETTINGS.constants["attacks.per_agent_and_month"], value=2.0)
    world = simulate(902, Settings(SETTINGS.constants | {many.name: many}), agents=40, days=25)
    looks = training.watcher_for(world).watch(judge.past_payments(world.payments))
    rows = np.array([training.see(asked) for asked in looks], dtype=np.float32)
    return training.Table(rows, world.payments.with_columns(world=pl.lit(902), weight=pl.lit(1.0)))


def lesson(
    owner: str = "acme",
    *,
    fine: bool = False,
    picked_with: float | None = None,
    numbers: Sequence[Sequence[float]] = NOTHING,
) -> Lesson:
    seen = Seen(tuple(numbers), 1.0, 10.0, "1", 0.1)
    truth = Truth(fine, Source.PERSON_LOOKED_BACK, 1.0)
    return Lesson("dec_1", owner, NOW, seen, truth, picked_with)


def test_real_payments_become_the_same_four_views_as_simulated_ones(table: training.Table) -> None:
    some = table.rows[::97]
    lessons = [lesson(numbers=views[:2].tolist()) for views in some]
    rows = retrain.samples_from(lessons).rows
    assert np.array_equal(rows, some.transpose(1, 0, 2).reshape(rows.shape), equal_nan=True)


def test_what_a_lesson_counts() -> None:
    assert retrain.weights_of([lesson()]) == [FULL]
    assert retrain.weights_of([lesson(fine=True)]) == [FULL], "a yes counts as much as a no"
    assert retrain.weights_of([lesson(picked_with=0.01)]) == [FULL]
    picked = [lesson(fine=True, picked_with=p) for p in (0.5, 0.02, 0.001)]
    assert retrain.weights_of(picked) == [2, 50, retrain.MOST_STANDS_FOR]
    assert retrain.samples_from([lesson()]).weight.sum() == pytest.approx(FULL)


def test_no_owner_teaches_most_of_it() -> None:
    lessons = [lesson("loud") for _ in range(96)] + [lesson(f"quiet {n}") for n in range(9)]
    weights = retrain.weights_of(lessons)
    assert sum(weights[:96]) == pytest.approx(0.2 * 105 * FULL)
    assert weights[96:] == [FULL] * 9
    two = retrain.weights_of([lesson("a")] * 9 + [lesson("b")])
    assert sum(two[:9]) == pytest.approx(5 * FULL), "with two owners, at most half"


def test_the_quick_score_equals_the_live_one(table: training.Table) -> None:
    data, forest = json.loads(CURRENT.read_text()), load_model().forest
    part = training.Table(table.rows[::53], table.about[::53])
    slow = [
        max(forest.score(row) for row in views[2:].astype(float).tolist()) for views in part.rows
    ]
    assert retrain.scores_of(data, part) == pytest.approx(slow, abs=1e-9)


def test_the_gates_can_say_no(table: training.Table) -> None:
    live = json.loads(CURRENT.read_text())

    def passed(new: dict[str, object]) -> list[bool]:
        return [gate["passed"] for gate in retrain.gates(new, live, live, table)]

    assert passed(live)[:2] == [True, True]
    assert passed(live | {"hold_at": 1000.0}) == [False, False, True], "it finds nothing"
    assert passed(live | {"hold_at": -1000.0}) == [True, True, False], "it holds everything"


def test_a_model_worn_down_in_small_steps_is_compared_with_the_first(table: training.Table) -> None:
    first = json.loads(CURRENT.read_text())
    worn = first | {"hold_at": 1000.0}
    found = {gate["name"]: gate["passed"] for gate in retrain.gates(worn, worn, first, table)}
    assert not found["simulated attacks"]
    assert not found["each type of attack"]


def test_one_forgotten_type_is_enough_to_say_no() -> None:
    kinds = [f"kind_{n}" for n in range(12)]
    old = {kind: {"share": 0.8} for kind in kinds}
    new = old | {"kind_3": {"share": 0.52}, "kind_4": {"share": 1.0}}
    worst, lost = retrain.most_lost(old, new)
    assert worst == "kind_3"
    assert lost == pytest.approx(0.28)
    average = [np.mean([kind["share"] for kind in found.values()]) for found in (old, new)]
    assert average[0] - average[1] < retrain.LESS_CAUGHT, "the average alone would let it through"
    assert retrain.forgets(old, new)
    assert not retrain.forgets(old, old)


def test_lessons_make_payments_like_them_look_riskier(
    table: training.Table, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Take an attack that the simulator does not show, and let people report a part of it."""
    monkeypatch.setattr(training, "TREES", 40)
    new = "runaway_agent"
    runs = table.about.with_row_index().filter(pl.col("attack") == new)
    first = runs.filter(pl.col("attack_id") == runs["attack_id"][0])["index"].to_list()
    lessons = [lesson(numbers=table.rows[n, :2].tolist()) for n in first[:40]]

    keep = ~np.isin(np.arange(len(table.rows)), first)
    others = training.Table(table.rows[keep], table.about.filter(pl.Series(keep)))
    without = training.samples(others, without=[new])
    like_them = (others.about["attack"] == new).to_numpy()

    def riskier_than(samples: training.Samples) -> float:
        """Return the share of honest payments that look safer than the middle one of these."""
        score = training.scores(training.fit(samples), others.rows, outside=False)
        return float((score[~others.attack] < np.median(score[like_them])).mean())

    assert riskier_than(without + retrain.samples_from(lessons)) > riskier_than(without) + 0.1


def test_simulated_worlds_are_kept_until_the_code_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(training, "AGENTS", 5)
    monkeypatch.setattr(training, "DAYS", 5)

    class Here:
        """Does the work in this process, where the smaller world counts."""

        def __enter__(self) -> "Here":
            return self

        def __exit__(self, *_: object) -> None: ...

        map = map

    monkeypatch.setattr(retrain, "helpers", Here)
    first = retrain.worlds([1], SETTINGS, tmp_path)
    monkeypatch.setattr(retrain, "helpers", None)  # A second simulation would fail.
    again = retrain.worlds([1], SETTINGS, tmp_path)
    assert np.array_equal(first.rows, again.rows, equal_nan=True)
    assert first.about.equals(again.about)
    monkeypatch.setattr(retrain, "_code", lambda _: "changed")
    with pytest.raises(TypeError):
        retrain.worlds([1], SETTINGS, tmp_path)
