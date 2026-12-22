"""Train the payment risk model on simulated worlds, and save it as a file that the service reads.

Three groups of worlds are never mixed: one to train on, one to set the scale and the two scores at
which a payment is held or blocked, and one to report results on.
"""

import math
import random
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import lightgbm as lgb
import numpy as np
import polars as pl
from numpy.typing import NDArray

from tillkeeper.risk.features import FEATURES, NAMES, read_features, without_claims
from tillkeeper.risk.memory import Asked
from tillkeeper.risk.trees import FORMAT
from tillkeeper_research.books import Books, public_facts
from tillkeeper_research.numbers import share
from tillkeeper_research.sim import judge
from tillkeeper_research.sim.run import Simulation, simulate
from tillkeeper_research.sim.settings import Settings
from tillkeeper_research.watch import Watcher, alone, without_chain

type Numbers = NDArray[np.float64]

TRAIN_ON = tuple(range(21, 33))
SET_ON = (41, 42, 43)
AGENTS, DAYS = 150, 60
HONEST_KEPT = 0.3
"""The share of honest payments that we train on. Each one kept counts for the ones left out."""
WEIGHT_PER_ATTACK = 20_000.0
"""Every type of attack weighs the same, whatever its number of payments."""
TREES = 250
SETTINGS: dict[str, Any] = {
    "objective": "binary",
    "learning_rate": 0.06,
    "num_leaves": 31,
    "min_data_in_leaf": 100,
    "feature_fraction": 0.6,
    "bagging_fraction": 0.6,
    "bagging_freq": 1,
    "lambda_l2": 5.0,
    "max_bin": 127,
    "monotone_constraints": [feature.direction for feature in FEATURES],
    "deterministic": True,
    "force_row_wise": True,
    "seed": 1,
    "verbose": -1,
}
HOLD_BUDGET = 0.02
BLOCK_BUDGET = 0.002
"""The most honest days of an agent on which a payment may be held, and blocked. Our own choice."""
REAL_SHARE = 0.001
"""An assumption: the share of real payments that are attacks. Simulated worlds have far more."""

VIEWS = ("everything", "no claims", "alone", "alone, no claims")
"""The four ways in which the model sees each payment. "Alone" means without the public chain and
without other owners. Training on all four teaches the model to do without."""


@dataclass(frozen=True)
class Table:
    """Payments as a model sees them, and the truth about each one."""

    rows: NDArray[np.float32]
    """Payments by views by features."""
    about: pl.DataFrame

    def __add__(self, other: "Table") -> "Table":
        """Put two tables under each other."""
        return Table(np.concatenate([self.rows, other.rows]), pl.concat([self.about, other.about]))

    @property
    def attack(self) -> NDArray[np.bool_]:
        """Say which payments belong to an attack."""
        return (self.about["attack"] != "").to_numpy()


@dataclass(frozen=True)
class Samples:
    """Rows to train on, one for each payment and view."""

    rows: NDArray[np.float32]
    attack: NDArray[np.bool_]
    weight: Numbers

    def __add__(self, other: "Samples") -> "Samples":
        """Put two sets under each other."""
        return Samples(
            np.concatenate([self.rows, other.rows]),
            np.concatenate([self.attack, other.attack]),
            np.concatenate([self.weight, other.weight]),
        )


def see(asked: Asked, *, chain: bool = True) -> list[list[float]]:
    """Return the four views of one payment. Without `chain` the payee's past is not known."""
    asked = asked if chain else without_chain(asked)
    seen = []
    for request, memory, around in (asked, alone(asked)):
        seen.append(read_features(request, memory, around))
        seen.append(read_features(without_claims(request), memory, around))
    return seen


def watcher_for(world: Simulation) -> Watcher:
    """Set up an empty memory for a simulated world."""
    books = Books(public_facts(world.wallets.to_dicts()))
    return Watcher(books, judge.policies(world.agents))


def read_world(seed: int, settings: Settings, *, to_train: bool = False) -> Table:
    """Simulate a world and note what a model sees at each payment.

    To train, we keep fewer honest payments, and hide the public chain for half of the payees, so
    that the model learns to do without.
    """
    honest_kept = HONEST_KEPT if to_train else 1.0
    world = simulate(seed, settings, agents=AGENTS, days=DAYS)
    rng = random.Random(f"{seed}/kept")  # noqa: S311 - a sample, not a secret
    keep = [bad != "" or rng.random() < honest_kept for bad in world.payments["attack"]]
    looks = watcher_for(world).watch(judge.past_payments(world.payments))
    # `see` has to run before the next payment, because the memory changes.
    rows = [
        see(asked, chain=not to_train or int(asked[0].payee[-1], 16) % 2 == 0)
        for asked, kept in zip(looks, keep, strict=True)
        if kept
    ]
    about = world.payments.select(
        "at", "agent", "attack", "attack_id", "case", "units", "fair_units", "settled"
    ).with_columns(world=pl.lit(seed), weight=pl.lit(1 / honest_kept))
    return Table(np.array(rows, dtype=np.float32), about.filter(pl.Series(keep)))


def weights(about: pl.DataFrame) -> Numbers:
    """Weigh the payments: the same for each type of attack, and less for a long attack."""
    run = pl.len().over("world", "attack_id")
    one = about.with_columns(one=1 / run.sqrt())
    every = pl.col("one").sum().over("attack")
    share = pl.col("one") / every * WEIGHT_PER_ATTACK
    found = one.select(pl.when(pl.col("attack") == "").then("weight").otherwise(share))
    return np.asarray(found.to_series().to_numpy(), dtype=np.float64)


def samples(table: Table, without: Collection[str] = ()) -> Samples:
    """Turn simulated payments into rows. `without` leaves out types of attack."""
    keep = (~table.about["attack"].is_in(list(without))).to_numpy()
    rows, about = table.rows[keep], table.about.filter(pl.Series(keep))
    views = rows.shape[1]
    return Samples(
        rows.transpose(1, 0, 2).reshape(-1, len(NAMES)),
        np.tile((about["attack"] != "").to_numpy(), views),
        np.tile(weights(about), views) / views,
    )


def fit(learn_from: Samples, hide: Collection[str] = ()) -> lgb.Booster:
    """Train the trees. `hide` takes away some of the numbers."""
    data = lgb.Dataset(
        hidden(learn_from.rows, hide),
        learn_from.attack.astype(np.float64),
        weight=learn_from.weight,
    )
    return lgb.train(SETTINGS, data, TREES)


def hidden(rows: NDArray[np.float32], names: Collection[str]) -> NDArray[np.float32]:
    """Make some numbers unknown everywhere."""
    if not names:
        return rows
    rows = rows.copy()
    rows[..., [NAMES.index(name) for name in names]] = np.nan
    return rows


def scores(model: lgb.Booster, rows: NDArray[np.float32], *, outside: bool) -> Numbers:
    """Score payments under the trust rule: the higher of with and without claims."""
    first = 0 if outside else 2
    both = [np.asarray(model.predict(rows[:, v], raw_score=True)) for v in (first, first + 1)]
    return np.asarray(np.maximum(*both), dtype=np.float64)


def by_day(about: pl.DataFrame, score: Numbers) -> pl.Series:
    """Return the highest score of each honest working day of each agent."""
    day = (pl.col("at") // 86400).alias("day")
    honest = about.with_columns(score=pl.Series(score)).filter(pl.col("attack") == "")
    return honest.group_by("world", "agent", day).agg(pl.col("score").max())["score"]


def limit_for(about: pl.DataFrame, score: Numbers, budget: float) -> float:
    """Return the score that at most this share of honest working days goes over."""
    return float(str(by_day(about, score).quantile(1 - budget, "higher"))) + 1e-9


def rising(
    score: Numbers, truth: NDArray[np.bool_], groups: int = 300
) -> list[tuple[float, float]]:
    """Find the share of attacks at each score, so that it never goes down as the score goes up.

    This is isotonic regression: neighbours that are in the wrong order are averaged.
    """
    order = np.argsort(score, kind="stable")
    # Small groups at the high end, where the attacks are.
    ends = np.unique(np.round(len(order) * (1 - np.geomspace(1, 1e-5, groups))).astype(int))
    blocks: list[list[float]] = []
    for part in np.split(order, ends[(ends > 0) & (ends < len(order))]):
        blocks.append([float(score[part].mean()), float(truth[part].mean()), float(len(part))])
        while len(blocks) > 1 and blocks[-2][1] >= blocks[-1][1]:
            at, share, size = blocks.pop()
            before = blocks[-1]
            total = before[2] + size
            before[0] = (before[0] * before[2] + at * size) / total
            before[1] = (before[1] * before[2] + share * size) / total
            before[2] = total
    return [(at, share) for at, share, _ in blocks]


def scale_for(score: Numbers, truth: NDArray[np.bool_], real_share: float) -> list[list[float]]:
    """Turn scores into log odds, and correct them for how rare attacks are in real life."""
    simulated = float(truth.mean())
    shift = _log_odds(real_share) - _log_odds(simulated)
    points = [
        [round(at, 6), round(_log_odds(min(max(share, 1e-5), 0.999)) + shift, 6)]
        for at, share in rising(score, truth)
    ]
    return [p for n, p in enumerate(points) if n == 0 or p[0] > points[n - 1][0]]


def _log_odds(share: float) -> float:
    return math.log(share / (1 - share))


def trees_of(model: lgb.Booster) -> Iterator[dict[str, list[Any]]]:
    """Write each tree as columns, with every question before its answers."""
    for tree in model.dump_model()["tree_info"]:
        columns: dict[str, list[Any]] = {
            k: [] for k in ("feature", "limit", "low", "high", "unknown_low", "value")
        }
        _add(columns, tree["tree_structure"])
        yield columns


def _add(columns: Mapping[str, list[Any]], node: Mapping[str, Any]) -> int:
    at = len(columns["feature"])
    ends = "leaf_value" in node
    limit = 0.0 if ends else node["threshold"]
    unknown_low = False
    if not ends:
        # Without unknown values in training, the library reads one as zero.
        unknown_low = node["default_left"] if node["missing_type"] == "NaN" else limit >= 0
    value = node["leaf_value"] if ends else node["internal_value"]
    row = (-1 if ends else node["split_feature"], limit, 0, 0, unknown_low, value)
    for column, item in zip(columns.values(), row, strict=True):
        column.append(item)
    if not ends:
        columns["low"][at] = _add(columns, node["left_child"])
        columns["high"][at] = _add(columns, node["right_child"])
    return at


def save(
    model: lgb.Booster, version: str, table: Table, real_share: float = REAL_SHARE
) -> dict[str, Any]:
    """Set the scale and the limits on worlds that the model has not seen, and write it all down."""
    with_all, by_itself = (scores(model, table.rows, outside=o) for o in (True, False))
    both = np.concatenate([with_all, by_itself])

    def limit(budget: float) -> float:
        # An installation may or may not know the chain. The higher limit keeps both in budget.
        return max(limit_for(table.about, s, budget) for s in (with_all, by_itself))

    return {
        "format": FORMAT,
        "version": version,
        "features": list(NAMES),
        "hold_at": limit(HOLD_BUDGET),
        "block_at": limit(BLOCK_BUDGET),
        "scale": scale_for(both, np.tile(table.attack, 2), real_share),
        "trees": list(trees_of(model)),
    }


def chances(points: Sequence[Sequence[float]], score: Numbers) -> Numbers:
    """Read many chances off a scale at once."""
    at, odds = np.array(points).T
    return np.asarray(1 / (1 + np.exp(-np.interp(score, at, odds))))


def caught(about: pl.DataFrame, score: Numbers, limit: float) -> dict[str, dict[str, float]]:
    """Return the share of attacks of each type with at least one payment over the limit."""
    runs = (
        about.with_columns(over=pl.Series(score) >= limit)
        .filter(pl.col("attack") != "")
        .group_by("attack", "world", "attack_id")
        .agg(pl.col("over").any())
        .group_by("attack")
        .agg(pl.col("over").sum(), runs=pl.len())
        .sort("attack")
    )
    return {kind: share(int(over), int(size)) for kind, over, size in runs.iter_rows()}
