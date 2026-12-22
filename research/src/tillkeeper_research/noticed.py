"""See how fast the model learns a type of attack that was not in its training.

We leave one type out of the simulated worlds that a model trains on. Then people notice a few
attacks of that type in other worlds, and each time they mark one payment as wrong. We train again
with those lessons, and count how many attacks of that type are caught in worlds that no model has
seen. All of this is simulated.
"""

import random
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import lightgbm as lgb
import numpy as np
import polars as pl

from tillkeeper.risk.outcomes import Source, Truth
from tillkeeper.service.lessons import Lesson, Seen
from tillkeeper_research import training
from tillkeeper_research.retrain import samples_from

LIVE = (61, 62, 63)
"""Worlds that stand for the time in which the model is in use. Used for nothing else."""
LOOKED_BACK = 50
"""Honest payments that people were asked about by chance: five a week, for ten weeks."""


@dataclass(frozen=True, slots=True)
class Tables:
    """The simulated worlds, by what they are for."""

    train: training.Table
    live: training.Table
    set_on: training.Table
    test_on: training.Table


def notice(
    live: training.Table, kind: str, count: int, *, seed: int, says: bool = False
) -> list[Lesson]:
    """Return the lessons after `count` attacks were noticed. `says` is what the person says.

    Payments that were picked by chance are there from the start. All of them were honest, because
    attacks are rare.
    """
    rng = random.Random(f"{kind}/{seed}")  # noqa: S311 - an experiment, not a secret
    about = live.about.with_row_index("row").filter(pl.col("settled"))
    honest = about.filter(pl.col("attack") == "")["row"].to_list()
    runs = about.filter(pl.col("attack") == kind).group_by("world", "attack_id").agg("row")
    wrong = [rng.choice(rows) for rows in runs.sort("world", "attack_id")["row"].to_list()]
    picked_with = LOOKED_BACK / len(honest)
    rng.shuffle(wrong)
    return [
        *(
            _lesson(live, row, fine=True, picked_with=picked_with)
            for row in rng.sample(honest, LOOKED_BACK)
        ),
        *(_lesson(live, row, fine=says, picked_with=None) for row in wrong[:count]),
    ]


def _lesson(live: training.Table, row: int, *, fine: bool, picked_with: float | None) -> Lesson:
    # Views 2 and 3 are what an installation of its own sees, with and without claims.
    seen = Seen(tuple(live.rows[row, view].tolist() for view in (2, 3)), 0.0, 0.0, "", 0.0)
    owner = str(live.about["agent"][row])
    truth = Truth(fine, Source.PERSON_LOOKED_BACK, 1.0)
    return Lesson(str(row), owner, datetime.now(UTC), seen, truth, picked_with)


def by_one_owner(lesson: Lesson) -> Lesson:
    """Let this lesson come from the same owner as all others that go through here."""
    return replace(lesson, owner="liar")


def try_out(
    tables: Tables,
    kind: str,
    lessons: Sequence[Lesson],
    *,
    on: training.Table,
    without: Collection[str],
) -> dict[str, Any]:
    """Train with these lessons, then see what is caught."""
    model, limit = _train(tables, lessons, without)
    score = training.scores(model, on.rows, outside=False)
    caught = training.caught(on.about, score, limit)
    others = [found["share"] for name, found in caught.items() if name != kind]
    return {
        "this_type": caught[kind],
        "other_types": round(float(np.mean(others)), 4),
        "honest_days_bothered": round(
            float((training.by_day(on.about, score) >= limit).to_numpy().mean()), 4
        ),
    }


def each_type(
    tables: Tables, lessons: Sequence[Lesson], on: Sequence[training.Table]
) -> list[dict[str, dict[str, float]]]:
    """Train with these lessons, then see what is caught of each type in each of these tables."""
    model, limit = _train(tables, lessons, ())
    return [
        training.caught(one.about, training.scores(model, one.rows, outside=False), limit)
        for one in on
    ]


def _train(
    tables: Tables, lessons: Sequence[Lesson], without: Collection[str]
) -> tuple[lgb.Booster, float]:
    """Train a model, and set its limit in the same way as for a real one."""
    rows = training.samples(tables.train, without=without)
    if lessons:
        rows += samples_from(lessons)
    model = training.fit(rows)
    score = training.scores(model, tables.set_on.rows, outside=False)
    return model, training.limit_for(tables.set_on.about, score, training.HOLD_BUDGET)
