"""The attacks on the website are real simulated runs, and hide nothing."""

import json
import pickle
import re
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from tillkeeper_research import attack_runs, money
from tillkeeper_research.attack_runs import AFTER, BEFORE, FIRST, Notes
from tillkeeper_research.sim.attacks import ATTACKS
from tillkeeper_research.sim.run import Simulation, simulate
from tillkeeper_research.sim.settings import Settings, read_settings

from tillkeeper.contracts import ReasonCode, Verdict
from tillkeeper.contracts.codes import Value, make_reason
from tillkeeper.replay import Answer

ROOT = Path(__file__).parent.parent.parent
SIZE = 100


@pytest.fixture(scope="module")
def world() -> Simulation:
    """A small world with many attacks."""
    settings = read_settings(ROOT / "results/payments.json").constants
    many = replace(settings["attacks.per_agent_and_month"], value=6.0)
    return simulate(903, Settings(settings | {many.name: many}), agents=20, days=20)


@pytest.fixture(scope="module")
def notes(world: Simulation) -> Notes:
    found: Notes = pickle.loads(pickle.dumps(attack_runs.replay(903, world, SIZE)))  # noqa: S301 - as between processes
    return found


def test_the_counts_are_the_ones_of_the_money_report(world: Simulation, notes: Notes) -> None:
    tally = money.replay(903, world, money.WAYS[f"cheapest_{SIZE}"])
    picked = attack_runs.pick([notes])
    assert sum(found["caught"]["of"] for found in picked.values()) == len(tally.attacks) > 10
    caught = sum(round(f["caught"]["share"] * f["caught"]["of"]) for f in picked.values())
    assert caught == len(tally.caught)
    assert sum(f["stolen_usd"] for f in picked.values()) == pytest.approx(
        tally.lost * SIZE, rel=0.01
    )


def test_a_run_shows_what_happened_and_no_address(notes: Notes) -> None:
    picked = attack_runs.pick([notes])
    assert not re.search(r"0x[0-9a-fA-F]{8}", json.dumps(picked))
    runs = [run for found in picked.values() for run in found["runs"]]
    assert len(runs) > 10
    for run in runs:
        rows = [row for row in run["rows"] if isinstance(row, list)]
        assert (rows[0][0], rows[0][4]) == (0, 1), "it starts with the attack"
        assert run["stolen_usd"] <= run["tried_usd"]
        stopped = [row for row in rows if row[4] and row[5] != "allow"]
        assert all(row[6] for row in stopped), "each stop has a reason"
        assert (run["caught_after"] is None) == (not stopped), "the first stop is always shown"


def test_a_long_attack_says_how_many_payments_are_left_out() -> None:
    rows = [{"n": n} for n in range(200)]
    found = list(attack_runs._short(rows, stop=100))
    shown = [row["n"] for row in found if isinstance(row, dict)]
    around = [*range(100 - BEFORE, 100 + AFTER + 1)]
    assert shown == [*range(FIRST), *around]
    assert [row for row in found if isinstance(row, int)] == [80, 79]
    assert sum(1 if isinstance(row, dict) else row for row in found) == 200
    assert list(attack_runs._short(rows[:20], stop=3)) == rows[:20], "a short one is complete"


def test_the_same_seed_picks_the_same_attacks(notes: Notes) -> None:
    assert attack_runs.pick([notes]) == attack_runs.pick([notes])
    assert attack_runs.pick([notes]).keys() == ATTACKS.keys()


def test_an_amount_in_a_reason_grows_with_the_payments() -> None:
    def why(code: ReasonCode, **values: Value) -> str:
        return attack_runs._why(Answer(Verdict.BLOCK, (make_reason(code, **values),)), 100)

    day = timedelta(days=1)
    budget = why(ReasonCode.OVER_BUDGET, limit=Decimal("0.041634"), window=day)
    assert budget == "This would go over the budget of $4.16 for 1 day."
    approval = why(ReasonCode.NEEDS_APPROVAL, limit=Decimal("0.5"))
    assert approval == "The owner wants to approve payments above $50.00."
    assert why(ReasonCode.UNUSUAL_AMOUNT, ratio=9.3).count("9.3") == 1, "a ratio stays the same"


def test_payees_get_letters() -> None:
    assert [attack_runs._letters(n) for n in (0, 25, 26, 53)] == ["A", "Z", "A2", "B3"]
