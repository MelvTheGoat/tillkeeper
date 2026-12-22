"""Lessons for the experiment come from the right payments."""

import numpy as np
import polars as pl
from tillkeeper_research import noticed, training

from tillkeeper.risk.features import NAMES

HONEST = 200


def small_table() -> training.Table:
    """Return 200 honest payments and 5 attacks of 4 payments each. Each row holds its number."""
    kinds = [""] * HONEST + ["overcharge"] * 20
    ids = [""] * HONEST + [f"a{n // 4}" for n in range(20)]
    size = len(kinds)
    about = pl.DataFrame(
        {
            "world": [1] * size,
            "attack": kinds,
            "attack_id": ids,
            "agent": [f"agent {n % 7}" for n in range(size)],
            "settled": [n != HONEST for n in range(size)],
        }
    )
    rows = np.zeros((size, 4, len(NAMES)), dtype=np.float32)
    rows[:, :, 0] = np.arange(size)[:, None]
    rows[:, :, 1] = np.arange(4)[None, :]
    return training.Table(rows, about)


def test_people_mark_one_payment_of_each_attack() -> None:
    lessons = noticed.notice(small_table(), "overcharge", 3, seed=0)
    wrong = [one for one in lessons if not one.truth.fine]
    assert len(lessons) == noticed.LOOKED_BACK + 3
    marked = [int(one.seen.numbers[0][0]) for one in wrong]
    assert all(row > HONEST for row in marked), "the first attack payment never settled"
    assert len({(row - HONEST) // 4 for row in marked}) == 3, "each from another attack"
    assert {one.picked_with for one in wrong} == {None}


def test_honest_payments_were_picked_by_chance() -> None:
    lessons = noticed.notice(small_table(), "overcharge", 0, seed=0)
    assert {one.truth.fine for one in lessons} == {True}
    assert {one.picked_with for one in lessons} == {noticed.LOOKED_BACK / HONEST}
    assert all(one.seen.numbers[0][0] < HONEST for one in lessons)
    views = {tuple(row[1] for row in one.seen.numbers) for one in lessons}
    assert views == {(2.0, 3.0)}, "what an installation of its own sees, with and without claims"


def test_the_seed_changes_who_notices_what() -> None:
    def ids(seed: int) -> list[str]:
        return [x.decision_id for x in noticed.notice(small_table(), "overcharge", 2, seed=seed)]

    assert ids(0) == ids(0)
    assert ids(0) != ids(1)


def test_a_liar_calls_attacks_fine_as_one_owner() -> None:
    lessons = noticed.notice(small_table(), "overcharge", 4, seed=0, says=True)
    told = [noticed.by_one_owner(one) for one in lessons if one.picked_with is None]
    assert {(one.owner, one.truth.fine) for one in told} == {("liar", True)}
    assert len(told) == 4
