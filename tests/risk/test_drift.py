"""Drift: zero for the same payments, high for others, and no answer from too few."""

import math
import random

import pytest

from tillkeeper.risk.drift import FEWEST, drift


def values(middle: float, size: int = 5000, seed: int = 1) -> list[float]:
    rng = random.Random(seed)  # noqa: S311 - test data
    return [rng.gauss(middle, 1) for _ in range(size)]


def test_the_same_kind_of_payments_show_almost_no_drift() -> None:
    assert drift(values(0), values(0)) == 0
    found = drift(values(0), values(0, seed=2))
    assert found is not None
    assert found < 0.01


def test_more_change_gives_a_higher_number() -> None:
    small, large = (drift(values(0), values(middle)) for middle in (0.2, 1))
    assert small is not None
    assert large is not None
    assert small < 0.1 < 0.25 < large


@pytest.mark.parametrize("sizes", [(FEWEST - 1, 5000), (5000, FEWEST - 1), (0, 0)])
def test_a_few_payments_prove_nothing(sizes: tuple[int, int]) -> None:
    assert drift(values(0, sizes[0]), values(1, sizes[1])) is None


def test_a_number_that_becomes_unknown_is_drift() -> None:
    half = [v if n % 2 else math.nan for n, v in enumerate(values(0))]
    found = drift(values(0), half)
    assert found is not None
    assert found > 0.25
    assert drift(half, half) == 0


def test_a_number_that_never_changes_can_start_to() -> None:
    assert drift([0.0] * 500, [0.0] * 500) == 0
    found = drift([0.0] * 500, [0.0] * 250 + [1.0] * 250)
    assert found is not None
    assert found > 0.25
    unknown = [math.nan] * 500
    assert drift(unknown, unknown) == 0
