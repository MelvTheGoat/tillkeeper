"""Counting what stops cost and what they save."""

from collections import Counter
from dataclasses import replace
from pathlib import Path

import polars as pl
import pytest
from tillkeeper_research import money
from tillkeeper_research.money import WAYS, Tally, Way
from tillkeeper_research.sim.run import Simulation, simulate
from tillkeeper_research.sim.settings import read_settings

from tillkeeper.risk.decide import read_costs

ROOT = Path(__file__).parent.parent.parent
TALLY = Tally(
    payments=Counter({False: 900, True: 100}),
    stopped=Counter({False: 9, True: 50}),
    asked=Counter({False: 9, True: 10}),
    stopped_tasks={(1, "a"), (1, "b"), (2, "a")},
    attacks={("theft", "1/a"), ("theft", "1/b"), ("overcharge", "1/c")},
    caught={("theft", "1/a"), ("overcharge", "1/c")},
    could_lose=10.0,
    lost=4.0,
)


@pytest.fixture(scope="module")
def world() -> Simulation:
    return simulate(902, read_settings(ROOT / "results/payments.json"), agents=20, days=20)


def test_the_sums_for_a_thousand_payments() -> None:
    found = money.per_thousand(TALLY, size=1, share=0.1)
    costs = read_costs()
    assert (found["loss_without"], found["loss"]) == (10.0, 4.0)
    assert found["honest_payments_stopped"] == 9.0
    assert found["honest_tasks_stopped"] == 3.0
    assert found["human_minutes"] == 19 * costs.minutes_to_answer
    spent = 3 * costs.stopped_task + found["human_minutes"] * costs.person_minute
    assert found["net_saving"] == pytest.approx(10 - 4 - spent, abs=0.01)


def test_every_type_of_attack_counts_the_same() -> None:
    assert TALLY.average_caught == (0.5 + 1) / 2
    assert (TALLY + TALLY).average_caught == TALLY.average_caught, "the same attacks again"


def test_larger_payments_change_the_loss_and_nothing_else() -> None:
    small, large = (money.per_thousand(TALLY, size, share=0.1) for size in (1, 100))
    assert large["loss"] == 100 * small["loss"]
    assert large["cost_of_stops_and_minutes"] == small["cost_of_stops_and_minutes"]


def test_fewer_attacks_mean_a_smaller_loss() -> None:
    rare, common = (money.per_thousand(TALLY, 1, share) for share in (0.001, 0.1))
    assert rare["loss"] == pytest.approx(common["loss"] / 100, abs=1e-4)


def test_every_way_sees_the_same_payments_and_the_rules_stop_some(world: Simulation) -> None:
    rules, fixed = (money.replay(902, world, WAYS[name]) for name in ("rules", "fixed"))
    real = world.payments.filter(pl.col("settled"))
    lost = (pl.col("units") - pl.col("fair_units")).clip(0)
    bad = float(real.filter(pl.col("attack") != "").select(lost)["units"].sum()) / 1e6
    assert rules.payments == fixed.payments
    assert rules.could_lose == fixed.could_lose <= bad + 1e-9
    assert fixed.lost <= rules.lost <= rules.could_lose
    assert rules.caught <= rules.attacks == fixed.attacks
    assert fixed.average_caught > rules.average_caught
    assert money.replay(902, world, WAYS["rules"]) == rules, "the same seed gives the same numbers"


def test_larger_payments_are_the_same_as_cheaper_mistakes() -> None:
    usual, costs = read_costs(), Way(model=True, size=100).costs
    assert costs == usual.times(0.01)
    assert costs.follow_up_share == usual.follow_up_share
    assert WAYS["rules"].costs is None
    worst = WAYS["worst_case_100"].costs
    assert worst == replace(costs, follow_up_share=1.0)


def test_what_follows_is_a_share(world: Simulation) -> None:
    found = money.what_follows([world])
    assert found["attacks"] > 0
    assert 0 < found["share_of_what_was_left"] < 1


def test_the_more_an_agent_may_spend_the_sooner_we_ask() -> None:
    rows = money.limits((10, 100, 1000, 10_000))
    blocks = [row["block"] for row in rows]
    assert blocks == sorted(blocks, reverse=True)
    asks = [row["hold"] for row in rows if row["hold"] is not None]
    assert asks == sorted(asks, reverse=True)
    assert asks
