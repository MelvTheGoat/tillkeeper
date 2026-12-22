"""The reader for saved decision trees."""

import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tillkeeper.risk.trees import BadModelError, read_file, read_forest, read_scale

NAMES = ("a", "b")
# Is a above 1? If not: -1. If it is, is b above 2? If not: 0.5, if it is: 3.
TREE: dict[str, list[Any]] = {
    "feature": [0, -1, 1, -1, -1],
    "limit": [1.0, 0, 2.0, 0, 0],
    "low": [1, 0, 3, 0, 0],
    "high": [2, 0, 4, 0, 0],
    "unknown_low": [True, False, False, False, False],
    "value": [0.2, -1.0, 1.0, 0.5, 3.0],
}


@pytest.mark.parametrize(
    ("row", "score"),
    [
        ([1, 9], -1.0),  # Exactly the limit is not above it.
        ([1.1, 2], 0.5),
        ([5, 5], 3.0),
        ([math.nan, 5], -1.0),  # Unknown goes where the tree says.
        ([5, math.nan], 3.0),
    ],
)
def test_a_tree_is_followed_to_its_end(row: list[float], score: float) -> None:
    forest = read_forest(NAMES, [TREE])
    assert forest.score(row) == score
    assert read_forest(NAMES, [TREE, TREE]).score(row) == 2 * score


@given(row=st.lists(st.floats(-5, 5) | st.just(math.nan), min_size=2, max_size=2))
def test_the_parts_add_up_to_the_score(row: list[float]) -> None:
    forest = read_forest(NAMES, [TREE])
    assert math.isclose(0.2 + sum(forest.parts(row)), forest.score(row))


@pytest.mark.parametrize(
    ("column", "at", "value"),
    [
        ("low", 0, 0),  # A tree that goes in circles would never end.
        ("high", 2, 1),
        ("high", 2, 99),
        ("feature", 0, 2),
        ("feature", 0, -2),
        ("limit", 0, math.nan),
        ("value", 1, math.inf),
    ],
)
def test_a_broken_tree_is_refused(column: str, at: int, value: float) -> None:
    broken = copy.deepcopy(TREE)
    broken[column][at] = value
    with pytest.raises(BadModelError):
        read_forest(NAMES, [broken])


def test_columns_of_different_length_are_refused() -> None:
    with pytest.raises(BadModelError, match="same length"):
        read_forest(NAMES, [TREE | {"value": [1.0]}])


def test_a_scale_goes_in_straight_lines_and_stops_at_its_ends() -> None:
    scale = read_scale([[0, -2], [1, 0], [2, 0]])
    assert scale.chance(1) == scale.chance(1.7) == 0.5
    assert math.isclose(scale.chance(0.5), 1 / (1 + math.e))
    assert scale.chance(-99) == scale.chance(0)
    assert scale.chance(99) == scale.chance(2)


@given(a=st.floats(-5, 5), b=st.floats(-5, 5))
def test_a_higher_score_never_gives_a_lower_chance(a: float, b: float) -> None:
    scale = read_scale([[-1, -7], [0, -2], [1, 3]])
    assert scale.chance(max(a, b)) >= scale.chance(min(a, b))


@pytest.mark.parametrize("points", [[], [[0, 1], [1, 0]], [[1, 0], [1, 1]], [[0, math.nan]]])
def test_a_scale_that_does_not_go_up_is_refused(points: list[list[float]]) -> None:
    with pytest.raises(BadModelError):
        read_scale(points)


def test_a_file_in_another_format_is_refused(tmp_path: Path) -> None:
    file = tmp_path / "model.json"
    file.write_text(json.dumps({"format": 99}))
    with pytest.raises(BadModelError, match="format"):
        read_file(file)
