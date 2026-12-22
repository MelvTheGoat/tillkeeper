"""The thief who learns: the plans make sense, and the exact limits hold against all of them."""

import random

import pytest
from tillkeeper_research import thief
from tillkeeper_research.thief import LIMITS_ONLY, WAYS, Plan, Target

from tillkeeper.risk.model import RiskModel, load_model

SIMPLE = Plan(0.4, 1.0, 1200, 0.0, 1, 9, copies=False, talks=True)


@pytest.fixture(scope="module")
def model() -> RiskModel:
    return load_model()


def test_a_thief_gets_the_whole_budget_if_only_limits_guard_it(model: RiskModel) -> None:
    assert Target(LIMITS_ONLY, model).steal(SIMPLE) == pytest.approx(10, abs=0.4)


@pytest.mark.parametrize(("way", "most"), [("new-0.50", 0.5), ("new-0.10", 0.1), ("new-0", 0)])
def test_no_plan_gets_more_than_the_limit_for_new_payees(
    model: RiskModel, way: str, most: float
) -> None:
    rng = random.Random(7)  # noqa: S311
    target = Target(way, model)
    assert max(target.steal(thief.any_plan(rng), n) for n in range(25)) <= most


def test_no_plan_gets_more_than_the_budget(model: RiskModel) -> None:
    rng = random.Random(8)  # noqa: S311
    for way in WAYS:
        target = Target(way, model, inside=True)
        assert max(target.steal(thief.any_plan(rng), n) for n in range(8)) <= 10


def test_an_owner_who_watches_loses_less(model: RiskModel) -> None:
    hasty = Plan(0.4, 1.0, 10, 0.0, 1, 9, copies=False, talks=True)
    calm = Target(LIMITS_ONLY, model).steal(hasty)
    watched = Target(LIMITS_ONLY, model, watched=True).steal(hasty)
    assert watched == pytest.approx(2)
    assert calm >= watched


def test_the_thief_learns_and_the_same_seed_gives_the_same_thief(model: RiskModel) -> None:
    target = Target(LIMITS_ONLY, model)
    first, again = (thief.learn_to_steal(target, 12, seed=3) for _ in range(2))
    assert first == again == sorted(first)
    assert thief.after([first, [0.0] * 12], 12) == {
        "average": pytest.approx(first[-1] / 2, abs=0.001),
        "most": pytest.approx(first[-1], abs=0.001),
    }


def test_a_changed_plan_stays_possible() -> None:
    rng = random.Random(9)  # noqa: S311
    plan = thief.any_plan(rng)
    for _ in range(300):
        plan = thief.change(plan, rng)
        assert thief.SMALLEST <= plan.amount <= thief.LARGEST
        assert thief.SHORTEST <= plan.gap <= thief.LONGEST
        assert plan.payees >= 1
