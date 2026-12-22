"""Test a small neural network that reads an agent's payments in order, against the trees.

It is only a test. The service does not use it. It needs one more library, so run it like this:

    uv run --with jax==0.12.2 python scripts/try_sequence_model.py

The network is a gated recurrent unit (GRU): after each payment it updates 32 numbers that stand
for everything it remembers about the agent. It sees the same numbers as the trees do. Both learn
from the same worlds, and both may bother the same share of honest working days.
"""

import json
import warnings
from collections.abc import Callable
from functools import partial, reduce
from operator import add
from pathlib import Path
from typing import Any

import jax
import jax.numpy as jnp
import lightgbm as lgb
import numpy as np
import polars as pl
from numpy.typing import NDArray
from tillkeeper_research import training
from tillkeeper_research.helpers import helpers
from tillkeeper_research.report import write_pages
from tillkeeper_research.sim.settings import read_settings

ROOT = Path(__file__).parent.parent
TRAIN_ON, SET_ON, TEST_ON = tuple(range(21, 27)), (41, 42), (11, 12, 13, 14)
"""Fewer training worlds than for the live model, because a network needs every payment."""
SIZE, LENGTH, BATCH, ROUNDS = 32, 64, 128, 12
VIEWS = (2, 3)
"""Without the public chain and other owners: with claims, and without them."""
type Weights = dict[str, jax.Array]
type Floats = NDArray[np.float32]


def cell(w: Weights, memory: jax.Array, seen: jax.Array) -> tuple[jax.Array, jax.Array]:
    """Read one payment: update the memory, and return a score."""
    both = jnp.concatenate([memory, seen], axis=-1)
    keep, mix = jnp.split(jax.nn.sigmoid(both @ w["gates"] + w["gates0"]), 2, axis=-1)
    new = jnp.tanh(jnp.concatenate([memory * mix, seen], axis=-1) @ w["new"] + w["new0"])
    memory = keep * memory + (1 - keep) * new
    hidden = jax.nn.relu(jnp.concatenate([memory, seen], axis=-1) @ w["mid"] + w["mid0"])
    return memory, (hidden @ w["out"] + w["out0"])[..., 0]


def read(w: Weights, seen: jax.Array) -> jax.Array:
    """Score payments in order. `seen` is time by agents by numbers."""
    return jax.lax.scan(partial(cell, w), jnp.zeros((seen.shape[1], SIZE)), seen)[1]


def loss(w: Weights, seen: jax.Array, truth: jax.Array, weight: jax.Array) -> jax.Array:
    """Return the usual loss for yes-or-no questions."""
    score = read(w, seen)
    each = jax.nn.softplus(score) - truth * score
    return (each * weight).sum() / weight.sum()


@jax.jit  # type: ignore[untyped-decorator, unused-ignore]
def step(w: Weights, m: Weights, v: Weights, n: int, *batch: jax.Array) -> Any:
    """Take one step of the Adam method."""
    rate = 3e-3 * jnp.minimum(1.0, 1.5 - n / STEPS)
    found = jax.grad(loss)(w, *batch)
    size = jnp.sqrt(sum((g**2).sum() for g in found.values()))
    found = {k: g / jnp.maximum(1.0, size) for k, g in found.items()}
    m = {k: 0.9 * m[k] + 0.1 * g for k, g in found.items()}
    v = {k: 0.999 * v[k] + 0.001 * g**2 for k, g in found.items()}
    w = {
        k: w[k] - rate * (m[k] / (1 - 0.9**n)) / (jnp.sqrt(v[k] / (1 - 0.999**n)) + 1e-8) for k in w
    }
    return w, m, v


STEPS = 1  # Set in `train`, before `step` is used for the first time.


class Ruler:
    """Puts every number on the same scale, and says which ones are unknown."""

    def __init__(self, rows: Floats) -> None:
        with warnings.catch_warnings():
            # Some numbers are always unknown in this view. They become zero.
            warnings.simplefilter("ignore", RuntimeWarning)
            self.middle = np.nan_to_num(np.nanmean(rows, axis=0))
            self.spread = np.nan_to_num(np.nanstd(rows, axis=0), nan=1.0) + 1e-3

    def __call__(self, rows: Floats) -> Floats:
        unknown = np.isnan(rows)
        scaled = np.clip((np.where(unknown, self.middle, rows) - self.middle) / self.spread, -6, 6)
        return np.concatenate([scaled, unknown], axis=-1).astype(np.float32)


def by_agent(about: pl.DataFrame) -> list[NDArray[np.int64]]:
    """Return the row numbers of each agent, in order of time."""
    order = about.with_row_index("row").group_by("world", "agent", maintain_order=True)
    return [rows["row"].to_numpy().astype(np.int64) for _, rows in order]


def train(table: training.Table, ruler: Ruler) -> Weights:
    """Train on pieces of 64 payments in a row."""
    global STEPS
    rng = np.random.default_rng(1)
    weight = training.weights(table.about).astype(np.float32)
    truth = table.attack.astype(np.float32)
    agents = by_agent(table.about)
    pieces = sum(len(rows) // LENGTH for rows in agents)
    STEPS = ROUNDS * (pieces // BATCH)
    wide = 2 * table.rows.shape[2]
    w: Weights = {}
    sizes = {"gates": (SIZE + wide, 2 * SIZE), "new": (SIZE + wide, SIZE)}
    for name, (a, b) in (sizes | {"mid": (SIZE + wide, 32), "out": (32, 1)}).items():
        w[name] = jnp.asarray(rng.normal(0, 1 / np.sqrt(a), (a, b)), dtype=jnp.float32)
        w[f"{name}0"] = jnp.zeros(b) + (1.0 if name == "gates" else 0.0)
    m = {k: jnp.zeros_like(x) for k, x in w.items()}
    v, n = m, 0
    for turn in range(ROUNDS):
        starts = [
            rows[at : at + LENGTH]
            for rows in agents
            for at in range(int(rng.integers(LENGTH)), len(rows) - LENGTH, LENGTH)
        ]
        order = rng.permutation(len(starts))
        for at in range(0, len(order) - BATCH, BATCH):
            here = np.stack([starts[i] for i in order[at : at + BATCH]], axis=1)
            view = int(rng.choice(VIEWS))
            n += 1
            batch = (ruler(table.rows[here, view]), truth[here], weight[here])
            w, m, v = step(w, m, v, n, *map(jnp.asarray, batch))
        print("round", turn + 1, "loss", float(loss(w, *map(jnp.asarray, batch))))
    return w


def score(w: Weights, ruler: Ruler, table: training.Table) -> training.Numbers:
    """Score whole histories. The higher of both views counts, as in the live service."""
    found = np.full((len(table.about), len(VIEWS)), -np.inf)
    fast = jax.jit(read)
    for rows in by_agent(table.about):
        # Filled up to a round length, so that the network is not built again for every agent.
        size = -(-len(rows) // 1024) * 1024
        for column, view in enumerate(VIEWS):
            seen = np.zeros((size, 1, 2 * table.rows.shape[2]), dtype=np.float32)
            seen[: len(rows), 0] = ruler(table.rows[rows, view])
            found[rows, column] = np.asarray(fast(w, jnp.asarray(seen)))[: len(rows), 0]
    return np.asarray(found.max(axis=1), dtype=np.float64)


def main() -> None:
    settings = read_settings(ROOT / "results/payments.json")
    whole = partial(training.read_world, settings=settings)
    with helpers() as pool:
        learn_from, set_on, test_on = (
            reduce(add, pool.map(whole, seeds)) for seeds in (TRAIN_ON, SET_ON, TEST_ON)
        )
    trees: lgb.Booster = training.fit(training.samples(learn_from))
    ruler = Ruler(learn_from.rows[::7, 2])
    network = train(learn_from, ruler)
    judges: dict[str, Callable[[training.Table], training.Numbers]] = {
        "trees": lambda t: training.scores(trees, t.rows, outside=False),
        "network": lambda t: score(network, ruler, t),
    }
    said = {name: (judge(set_on), judge(test_on)) for name, judge in judges.items()}
    a, b = said["trees"], said["network"]
    said["both"] = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    found: dict[str, Any] = {"worlds": len(TRAIN_ON), "numbers_remembered": SIZE}
    for name, (first, second) in said.items():
        limit = training.limit_for(set_on.about, first, training.HOLD_BUDGET)
        caught = training.caught(test_on.about, second, limit)
        days = (training.by_day(test_on.about, second) >= limit).mean()
        found[name] = {
            "average": round(float(np.mean([c["share"] for c in caught.values()])), 4),
            "honest_days_bothered": round(float(str(days)), 4),
            "attacks": caught,
        }
        print(name, found[name]["average"], found[name]["honest_days_bothered"])
    results = ROOT / "results/sequence_model.json"
    results.write_text(json.dumps(found, indent=2) + "\n")
    write_pages(ROOT)


if __name__ == "__main__":
    main()
