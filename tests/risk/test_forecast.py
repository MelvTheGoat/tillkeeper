"""The forecast: possible futures made of past days."""

import random
import statistics

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tillkeeper.risk.forecast import DAY, ENOUGH_DAYS, MONTH, Forecast, make_forecast


def office(days: int, amount: float, seed: int = 1) -> list[float]:
    """An agent that spends from 9 to 17 o'clock, some days more than others."""
    rng = random.Random(seed)  # noqa: S311 - made-up days, not a secret
    hours: list[float] = []
    for _ in range(days):
        busy = amount * rng.uniform(0.5, 1.5)
        hours += [busy / 8 if 9 <= hour < 17 else 0.0 for hour in range(DAY)]
    return hours


def made(own: list[float], *others: list[float]) -> Forecast:
    forecast = make_forecast(own, others, seed="test")
    assert forecast is not None
    return forecast


def test_a_steady_agent_goes_on_as_before() -> None:
    day = made(office(40, 8.0)).spending(DAY)
    assert 3 < day.low < day.middle < day.high < 15
    assert day.middle == pytest.approx(8, rel=0.2)
    month = made(office(40, 8.0)).spending(MONTH)
    assert month.middle == pytest.approx(240, rel=0.2)


def test_the_time_of_day_counts() -> None:
    # The past ends at midnight, so nothing happens in the next hour. At 9 o'clock it starts.
    assert made(office(40, 8.0)).spending(1).high == 0
    assert made(office(40, 8.0)[: -DAY + 9]).spending(1).middle > 0.4


def test_the_same_question_gets_the_same_answer() -> None:
    own = office(20, 3.0)
    assert make_forecast(own, seed="a") == make_forecast(own, seed="a")
    assert make_forecast(own, seed="a") != make_forecast(own, seed="b")


def test_without_a_whole_day_there_is_no_forecast() -> None:
    assert make_forecast([]) is None
    assert make_forecast([1.0] * (DAY - 1)) is None
    assert make_forecast([0.0] * 100, [[0.0] * 100]) is not None, "a quiet agent stays quiet"


def test_a_new_agent_borrows_the_rhythm_but_not_the_level() -> None:
    rich, new = office(60, 1000.0), office(2, 1.0)
    forecast = made(new, rich)
    assert forecast.own_days == 2
    assert forecast.borrowed_days == ENOUGH_DAYS - 2
    day = forecast.spending(DAY)
    assert 0 < day.low < 1 < day.high < 20, "the other agent spends a thousand times more"
    assert made(office(20, 1.0), rich).borrowed_days == 0


def test_a_new_agent_gets_a_wider_range() -> None:
    def width(days: int) -> float:
        found = made(office(days, 5.0)).spending(MONTH)
        return found.high / found.low

    assert width(3) > width(30)


def test_a_budget_that_is_too_small_runs_out() -> None:
    past = office(40, 8.0)
    forecast = made(past)
    enough, short = forecast.run_out(past, DAY, 1e6), forecast.run_out(past, DAY, 6.0)
    assert (enough.month, enough.likely_after) == (0, None)
    assert short.hour <= short.day <= short.month
    assert short.day > 0.5
    assert short.likely_after is not None
    assert short.likely_after <= 2 * DAY


hours = st.lists(st.sampled_from([0.0, 0.0, 1.0, 2.5]), min_size=1, max_size=60)


@settings(max_examples=60, deadline=None)
@given(hours, st.lists(st.sampled_from([0.0, 1.0, 4.0]), min_size=MONTH, max_size=MONTH), st.data())
def test_running_out_is_found_at_the_right_hour(
    past: list[float], future: list[float], data: st.DataObject
) -> None:
    window = data.draw(st.integers(1, 80))
    limit = data.draw(st.sampled_from([0.0, 3.5, 20.0, 100.0]))
    found = Forecast(1, 0, (tuple(future),)).run_out(past, window, limit)
    every = [0.0] * window + past + future
    start = window + len(past)
    slow = next(
        (h for h in range(1, MONTH + 1) if sum(every[start + h - window : start + h]) > limit), None
    )
    assert found.likely_after == slow
    assert found.month == (slow is not None)


def test_eight_of_ten_real_days_land_in_the_range() -> None:
    inside = []
    for seed in range(60):
        hours = office(61, 5.0, seed)
        day = made(hours[:-DAY]).spending(DAY)
        inside.append(day.low <= sum(hours[-DAY:]) <= day.high)
    assert 0.7 <= statistics.fmean(inside) <= 1
