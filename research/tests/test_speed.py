"""Speed and cost: which speed counts as reached, and what 1,000 checks cost."""

from typing import Any

import pytest
from tillkeeper_research.speed import cost_of_1000, fastest, prices


def step(rate: int, p99: float, *, answers: int | None = None, wrong: int = 0) -> dict[str, Any]:
    done = rate * 10 if answers is None else answers
    return {"asked_per_second": rate, "p99_ms": p99, "answers": done, "wrong": wrong}


@pytest.mark.parametrize(
    ("steps", "reached"),
    [
        ([step(50, 10), step(100, 49), step(200, 51)], 100),
        ([step(50, 10), step(100, 60), step(200, 40)], 50),
        ([step(50, 10), step(100, 40, answers=900)], 50),
        ([step(50, 10), step(100, 40, wrong=1)], 50),
        ([step(50, 51)], 0),
    ],
    ids=["too slow", "a lucky later step does not count", "fell behind", "an error", "never"],
)
def test_the_highest_speed_that_keeps_the_goal(steps: list[dict[str, Any]], reached: int) -> None:
    assert fastest(steps, 10, under_ms=50) == reached


def test_the_cost_of_1000_checks() -> None:
    price, found = prices(), cost_of_1000(1, 2, 1000)
    # Two machines for an hour, for the 3,600 checks of that hour.
    assert found["machines"] == pytest.approx(2 * price["machine"]["usd_per_hour"] / 3.6)
    # A million bytes, kept for a year.
    assert found["disk"] == pytest.approx(0.001 * price["disk"]["usd_per_gb_month"] * 12)


def test_every_price_has_a_source_and_a_date() -> None:
    for name in ("machine", "disk"):
        assert prices()[name]["source"].startswith("https://")
        assert prices()[name]["seen"]
