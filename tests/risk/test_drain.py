"""The slow-drain test: it finds a rise over days, and stays silent if nothing changed."""

import random

import pytest

from tillkeeper.risk.drain import FEWEST_DAYS, LAG, find_drains


def days(count: int, seed: int, level: float = 10.0) -> list[float]:
    """Days that go up and down by chance, with some empty ones."""
    rng = random.Random(seed)  # noqa: S311 - made-up days, not a secret
    return [level * rng.lognormvariate(0, 0.6) * (rng.random() < 0.8) for _ in range(count)]


def test_false_warnings_are_as_rare_as_the_owner_asked() -> None:
    """The days are alike here, so every warning is a false one."""
    for limit in (30, 100):
        warnings = sum(len(list(find_drains(days(400, seed), limit))) for seed in range(60))
        assert warnings <= 60 * 400 / limit


def test_a_rise_is_found_within_weeks() -> None:
    found_after = []
    for seed in range(40):
        spent = [a + b for a, b in zip(days(120, seed), [0.0] * 80 + [8.0] * 40, strict=True)]
        warnings = [w for w in find_drains(spent, 100, name="x") if w.day >= 80]
        if warnings:
            found_after.append(warnings[0].day - 80)
            assert warnings[0].now > warnings[0].usual
            assert warnings[0].extra > 0
    assert len(found_after) >= 38, "a rise of about the usual spending"
    assert sorted(found_after)[len(found_after) // 2] <= 21


def test_it_says_about_when_the_rise_started() -> None:
    spent = days(80, 5) + [30.0] * 20
    first = next(w for w in find_drains(spent, 100) if w.day >= 80)
    assert first.since == pytest.approx(80, abs=6)


def test_a_rise_that_goes_on_is_reported_again() -> None:
    spent = days(80, 5) + [30.0] * 40
    assert len([w for w in find_drains(spent, 100) if w.day >= 80]) >= 2


def test_less_spending_is_never_a_drain() -> None:
    for seed in range(20):
        spent = days(80, seed) + days(40, seed + 100, level=1.0)
        assert not [w for w in find_drains(spent, 100) if w.day >= 85]


def test_a_new_agent_gets_no_warning() -> None:
    growing = [float(day) for day in range(LAG + FEWEST_DAYS)]
    assert list(find_drains(growing, 10)) == []
    assert list(find_drains([], 10)) == []


def test_leaving_out_old_days_does_not_change_the_answer() -> None:
    """The service reads only the last months, so the first day moves on every day."""
    spent = [float(round(amount / 10)) for amount in days(300, 3)] + [4.0] * 30
    everything = {w.day for w in find_drains(spent, 100, name="a") if w.day >= 290}
    for gone in (1, 40, 120):
        newer = find_drains(spent[gone:], 100, name="a", first=gone)
        assert {w.day + gone for w in newer if w.day + gone >= 290} == everything
    assert everything


def test_the_same_days_give_the_same_answer() -> None:
    spent = [0.0] * 60 + [5.0] * 20
    assert list(find_drains(spent, 50, name="a")) == list(find_drains(spent, 50, name="a"))
