"""Train a new risk model on the simulator and on what became of real payments.

Real lessons are few, and some are wrong. So they are added to the simulated worlds, and do not
replace them. A new model must then do at least as well as the live one on worlds that neither has
seen. After that it runs in silence next to the live one: see tillkeeper.service.models.
"""

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from functools import partial, reduce
from operator import add
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

import tillkeeper.risk
import tillkeeper_research.sim
from tillkeeper.risk.features import NAMES
from tillkeeper.risk.model import CURRENT
from tillkeeper.service.lessons import Lesson
from tillkeeper_research import training
from tillkeeper_research.helpers import helpers
from tillkeeper_research.sim.settings import Settings

GATE_ON = (51, 52, 53, 54)
"""Worlds that decide if a new model is good enough. They are used for nothing else."""
ALONE = {
    "over_others_price": np.nan,
    "payee_others": np.nan,
    "payee_age": np.nan,
    "payee_payers": np.nan,
    "payee_repeat_share": np.nan,
    "payees_linked": 0.0,
}
"""What an installation with one owner and no view of the public chain sees in place of a fact."""
WEIGHT_PER_LESSON = 150.0
"""How much one real payment counts if a person is sure about it. One simulated attack counts for
about as much: all of one type count 20,000 together, and there are 82 to 137 of each type."""
MOST_STANDS_FOR = 100.0
"""A payment that was picked by chance counts for those that were not, but for at most this many."""
MOST_FROM_ONE_OWNER = 0.2
"""No owner may teach the model more than this share of its lessons, if there are enough others.
Otherwise one who lies could teach it to let their own attack through somewhere else."""
LESS_CAUGHT = 0.03
"""A new model may find this much less than an old one, because four worlds are not many."""
LESS_OF_ONE_TYPE = 0.1
"""It may find this much less of a single type. If only the average counted, somebody who lies could
make it forget one type. We chose it with scripts/report_learning.py: without lies, 1 of 20 models
fails it by chance, and then the old one stays."""
HONEST_DAYS_BOTHERED = 1.5 * training.HOLD_BUDGET


def samples_from(lessons: Sequence[Lesson]) -> training.Samples:
    """Turn real payments into rows to train on, in the same four views as simulated ones."""
    seen = np.array([lesson.seen.numbers for lesson in lessons], dtype=np.float32)
    seen = seen.reshape(len(lessons), 2, len(NAMES))
    alone = seen.copy()
    alone[..., [NAMES.index(name) for name in ALONE]] = list(ALONE.values())
    rows = np.concatenate([seen, alone], axis=1)
    views = rows.shape[1]
    weights = np.tile(np.array(weights_of(lessons), dtype=np.float64), views) / views
    wrong = np.array([not lesson.truth.fine for lesson in lessons], dtype=np.bool_)
    return training.Samples(
        rows.transpose(1, 0, 2).reshape(-1, len(NAMES)), np.tile(wrong, views), weights
    )


def weights_of(lessons: Sequence[Lesson]) -> list[float]:
    """Say how much each lesson counts.

    A yes and a no count the same, so that they cancel out if people disagree about such payments. A
    fine payment that was picked by chance counts for the others like it.
    """
    weights = [
        lesson.truth.weight
        * (
            min(1 / lesson.picked_with, MOST_STANDS_FOR)
            if lesson.truth.fine and lesson.picked_with is not None
            else WEIGHT_PER_LESSON
        )
        for lesson in lessons
    ]
    owners = defaultdict[str, float](float)
    for lesson, weight in zip(lessons, weights, strict=True):
        owners[lesson.owner] += weight
    most = max(MOST_FROM_ONE_OWNER, 1 / max(len(owners), 1)) * sum(weights)
    return [
        weight * min(1.0, most / owners[lesson.owner])
        for lesson, weight in zip(lessons, weights, strict=True)
    ]


def worlds(
    seeds: Collection[int], settings: Settings, folder: Path, *, to_train: bool = False
) -> training.Table:
    """Simulate worlds, or take them from an earlier time if no code or setting has changed."""
    name = f"{'train' if to_train else 'look'}-{'-'.join(map(str, seeds))}-{_code(settings)}"
    place = folder / name
    if (place / "about.parquet").exists():
        about = pl.read_parquet(place / "about.parquet")
        return training.Table(np.load(place / "rows.npy"), about)
    read = partial(training.read_world, settings=settings, to_train=to_train)
    with helpers() as pool:
        table = reduce(add, pool.map(read, seeds))
    place.mkdir(parents=True, exist_ok=True)
    np.save(place / "rows.npy", table.rows)
    table.about.write_parquet(place / "about.parquet")
    return table


def _code(settings: Settings) -> str:
    """Return a fingerprint of everything that a simulated world depends on."""
    here = Path(__file__).parent
    folders = [Path(package.__path__[0]) for package in (tillkeeper.risk, tillkeeper_research.sim)]
    files = [here / name for name in ("training.py", "watch.py", "books.py")]
    files += [f for folder in folders for f in sorted(folder.rglob("*.py"))]
    digest = hashlib.sha256(repr(sorted(settings.constants.items())).encode())
    for file in files:
        digest.update(file.read_bytes())
    return digest.hexdigest()[:12]


def scores_of(model: dict[str, Any], table: training.Table) -> training.Numbers:
    """Score payments with a saved model, as an installation of its own would see them."""
    views = (table.rows[:, view] for view in (2, 3))
    return np.asarray(np.maximum(*(_walk(model["trees"], rows) for rows in views)))


def _walk(trees: Sequence[dict[str, Any]], rows: Any) -> training.Numbers:
    """Do what tillkeeper.risk.trees does, for many rows at once."""
    rows = np.asarray(rows, dtype=np.float64)
    total = np.zeros(len(rows))
    for tree in trees:
        feature, low, high = (np.array(tree[k]) for k in ("feature", "low", "high"))
        limit, value = (np.array(tree[k], dtype=np.float64) for k in ("limit", "value"))
        unknown_low = np.array(tree["unknown_low"], dtype=np.bool_)
        at, walking = np.zeros(len(rows), dtype=np.int64), np.arange(len(rows))
        while len(walking := walking[feature[at[walking]] >= 0]):
            here = at[walking]
            found = rows[walking, feature[here]]
            goes_low = np.where(np.isnan(found), unknown_low[here], found <= limit[here])
            at[walking] = np.where(goes_low, low[here], high[here])
        total += value[at]
    return total


def most_lost(
    old: Mapping[str, Mapping[str, float]], new: Mapping[str, Mapping[str, float]]
) -> tuple[str, float]:
    """Return the type of attack that the new model forgot most of, and how much of it."""
    lost = {kind: old[kind]["share"] - new[kind]["share"] for kind in old}
    worst = max(lost, key=lambda kind: lost[kind])
    return worst, lost[worst]


def _average(caught: Mapping[str, Mapping[str, float]]) -> float:
    return float(np.mean([kind["share"] for kind in caught.values()]))


def forgets(old: Mapping[str, Mapping[str, float]], new: Mapping[str, Mapping[str, float]]) -> bool:
    """Say if a new model finds too little to replace an old one."""
    less = _average(old) - _average(new)
    return less > LESS_CAUGHT or most_lost(old, new)[1] > LESS_OF_ONE_TYPE


def gates(
    new: dict[str, Any], live: dict[str, Any], first: dict[str, Any], table: training.Table
) -> list[dict[str, Any]]:
    """Compare a new model with the live one on worlds that neither has seen.

    `first` is the model that came with Tillkeeper. Without it, many small steps could make the live
    one forget everything.
    """
    kinds, bothered = [], []
    for model in (new, live, first):
        score = scores_of(model, table)
        kinds.append(training.caught(table.about, score, model["hold_at"]))
        over = (training.by_day(table.about, score) >= model["hold_at"]).to_numpy()
        bothered.append(float(over.mean()))
    caught = [_average(found) for found in kinds]
    worst, lost = max((most_lost(old, kinds[0]) for old in kinds[1:]), key=lambda one: one[1])
    return [
        {
            "name": "simulated attacks",
            "passed": caught[0] >= max(caught[1:]) - LESS_CAUGHT,
            "says": f"It finds {caught[0]:.1%} of simulated attacks, averaged over the types. The"
            f" live model finds {caught[1]:.1%}, and the first one {caught[2]:.1%}.",
        },
        {
            "name": "each type of attack",
            "passed": lost <= LESS_OF_ONE_TYPE,
            "says": f"It forgot most about {worst.replace('_', ' ')}: it finds {max(lost, 0):.0%}"
            f" fewer than the live or the first model. At most {LESS_OF_ONE_TYPE:.0%} is fine.",
        },
        {
            "name": "simulated honest days",
            "passed": bothered[0] <= HONEST_DAYS_BOTHERED,
            "says": f"It holds a payment on {bothered[0]:.1%} of honest working days. The live"
            f" model does on {bothered[1]:.1%}. At most {HONEST_DAYS_BOTHERED:.1%} is fine.",
        },
    ]


def learn(
    version: str,
    lessons: Sequence[Lesson],
    live: dict[str, Any],
    settings: Settings,
    folder: Path,
) -> tuple[str, dict[str, Any]]:
    """Train a new model and test it. Returns the file and the report."""
    train_on = worlds(training.TRAIN_ON, settings, folder, to_train=True)
    rows = training.samples(train_on)
    if lessons:
        rows += samples_from(lessons)
    model = training.fit(rows)
    data = training.save(model, version, worlds(training.SET_ON, settings, folder))
    sources = Counter(str(lesson.truth.source) for lesson in lessons)
    report = {
        "learned_from": {
            "simulated_payments": len(train_on.about),
            "lessons": dict(sorted(sources.items())),
            "wrong": sum(not lesson.truth.fine for lesson in lessons),
            "owners": len({lesson.owner for lesson in lessons}),
        },
        "gates": gates(
            data, live, json.loads(CURRENT.read_text()), worlds(GATE_ON, settings, folder)
        ),
    }
    return json.dumps(data, separators=(",", ":")), report
