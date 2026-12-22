"""The scripts that measure forecasts and drains must measure the right thing."""

import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from tillkeeper_research import drains, spending
from tillkeeper_research.sim.run import Simulation
from tillkeeper_research.sim.settings import read_settings

RESULTS = Path(__file__).parents[2] / "results"


@pytest.fixture(scope="module")
def world() -> Simulation:
    """Return a small world without attacks."""
    old = drains.AGENTS
    drains.AGENTS = 12
    try:
        return drains.honest_world(7, read_settings(RESULTS / "payments.json"))
    finally:
        drains.AGENTS = old


def test_nobody_attacks_in_an_honest_world(world: Simulation) -> None:
    assert (world.payments["attack"] == "").all()


def test_a_drain_adds_about_the_promised_money(world: Simulation) -> None:
    drained = drains.add_drains(world, 7, 1.0)
    assert len(drained.starts) >= 5
    both = drained.world.payments
    added = both.filter(pl.col("attack") != "")
    assert both.height == world.payments.height + added.height
    assert both["at"].is_sorted()
    for agent, start in drained.starts.items():
        mine = world.payments.filter((pl.col("agent") == agent) & pl.col("settled"))
        before = mine.filter(pl.col("at") < start * drains.DAY)
        extra = added.filter(pl.col("agent") == agent)
        assert set(extra["payee"]) <= set(before["payee"]), "the seller is known"
        assert set(extra["units"]) <= set(before["units"]), "the prices are usual"
        first = int(mine["at"].to_list()[0] // drains.DAY)
        usual = int(before["units"].sum()) / (start - first)
        a_day = int(extra["units"].sum()) / drains.LASTS
        largest = int(before["units"].to_list()[0]) if extra.is_empty() else max(extra["units"])
        assert abs(a_day - usual) * drains.LASTS <= max(largest, max(before["units"]))


def test_the_days_and_hours_hold_all_the_money(world: Simulation) -> None:
    settled = world.payments.filter("settled")
    last = int(world.payments["at"].to_list()[-1] // drains.DAY)
    total = int(settled["units"].sum()) / 1e6
    by_day = drains.daily(world.payments, last)
    assert sum(sum(days) for _, days in by_day.values()) == pytest.approx(total)
    by_hour = spending.hourly(settled)
    assert sum(map(sum, by_hour.values())) == pytest.approx(total)
    assert all(hours[0] > 0 for hours in by_hour.values()), "the past starts with a payment"


def test_the_weekly_rule_gets_no_more_false_warnings_than_allowed(world: Simulation) -> None:
    last = int(world.payments["at"].to_list()[-1] // drains.DAY)
    honest = drains.daily(world.payments, last)
    times = drains.same_rate_rule(honest, 4)
    assert drains.false_warnings(drains.weekly_rule(times), honest)[0] <= 4
    assert drains.false_warnings(drains.weekly_rule(times * 0.9), honest)[0] > 4


def test_a_warning_is_right_only_if_the_budget_ends_within_a_day() -> None:
    steady = {"a": [1.0] * (24 * 60)}
    found, dates = spending.follow_budgets(steady, 720, (0.5,), seed=3)
    ours = found["50% chance"]
    assert ours.budgets <= 1
    assert ours.right <= ours.warnings
    assert all(0 <= chance <= 1 for chance, _ in dates.chance)


def results() -> dict[str, Any]:
    found: dict[str, Any] = json.loads((RESULTS / "forecast.json").read_text())
    return found


def test_what_the_page_says_about_the_simple_rules_is_true() -> None:
    simulated, public = (results()[f"{name}_forecast"]["hours"] for name in ("simulated", "public"))
    for one in (*simulated.values(), *public.values()):
        ours = one["error"].pop("ours")
        assert ours < min(one["error"].values()), "the average error is always lower"
    for one in simulated.values():
        ours = one["middle_error"].pop("ours")
        assert ours <= min(one["middle_error"].values())
    day = public["24"]["middle_error"]
    assert day["same_as_last_time"] < day["ours"], "the page admits this"
    assert public["168"]["inside_range"]["share"] < 0.8, "and this"


def test_the_owner_gets_fewer_false_warnings_than_the_limit_promises() -> None:
    for one in results()["simulated_drain"]["limits"]:
        assert one["days_for_each_false_warning"] >= one["limit"]
        assert one["weekly_rule_false_warnings"] <= one["false_warnings"]
