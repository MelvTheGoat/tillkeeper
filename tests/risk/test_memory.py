"""What Tillkeeper remembers about an agent."""

import json
import math
import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tillkeeper.risk.memory import (
    DAY,
    MOST_OFFERS,
    MOST_PAYEES,
    MOST_RECENT,
    WELL_KNOWN_PLACES,
    AgentMemory,
    Habit,
    offer_of,
)


def busy(payments: int = 500, seed: int = 1) -> AgentMemory:
    rng, memory, at = random.Random(seed), AgentMemory(), 1.7e9  # noqa: S311
    for _ in range(payments):
        at += rng.expovariate(1 / 600)
        shop = rng.randrange(400)
        memory.learn(
            at,
            rng.uniform(0.001, 5),
            f"0x{shop:040x}",
            f"https://shop-{shop}.example/{rng.randrange(5)}",
            f"place-{rng.randrange(40)}",
            rng.uniform(-0.1, 0.1),
        )
    return memory


def test_a_memory_survives_being_saved() -> None:
    memory = busy()
    again = AgentMemory.load(json.loads(json.dumps(memory.save())))
    assert again.save() == memory.save()
    for m in (memory, again):
        m.learn(1.8e9, 1.0, "0x1", "https://shop-1.example/1", "place-1")
    assert again.save() == memory.save()


def test_a_memory_stays_small() -> None:
    memory = busy(5000)
    assert len(memory.payees) == MOST_PAYEES
    assert len(memory.offers) == MOST_OFFERS
    assert len(memory.recent) <= MOST_RECENT
    assert len(memory.places) <= WELL_KNOWN_PLACES
    assert len(json.dumps(memory.save())) < 150_000


def test_the_payee_used_longest_ago_is_dropped_first() -> None:
    memory = AgentMemory()
    for n in range(MOST_PAYEES):
        memory.learn(n + 1.0, 1.0, f"p{n}")
    memory.learn(1000.0, 1.0, "p0")
    memory.learn(1001.0, 1.0, "new")
    assert "p0" in memory.payees
    assert "p1" not in memory.payees


@pytest.mark.parametrize(
    ("said", "bad"),
    [
        ("delivered", 0),
        ("payment_failed", 0),
        ("not_delivered", 1),
        ("worse_than_agreed", 1),
        ("refunded", 1),
    ],
)
def test_only_a_complaint_changes_the_memory(said: str, bad: int) -> None:
    """An agent's word may never lower a risk, so praise is worth nothing."""
    memory = AgentMemory()
    memory.learn(1.0, 1.0, "p")
    before = memory.save()
    memory.hear("p", said)
    memory.hear("stranger", said)
    assert memory.payees["p"].bad == bad
    assert (memory.save() == before) == (bad == 0)


def test_the_private_part_of_an_address_is_not_kept() -> None:
    memory = AgentMemory()
    address = "https://ada:secret@shop.example/people/ada-lovelace?token=hunter2"
    memory.learn(1.0, 1.0, "p", address)
    kept = json.dumps(memory.save())
    assert "shop.example" in kept
    assert not any(word in kept for word in ("ada", "secret", "lovelace", "hunter2"))


def test_an_offer_is_the_same_whatever_the_question() -> None:
    site, offer = offer_of("https://Shop.example/maps/?q=paris")
    assert site == "shop.example"
    assert offer == offer_of("https://shop.example/maps?q=rome")[1]
    assert offer != offer_of("https://shop.example/weather")[1]
    assert offer_of(None) == offer_of("") == offer_of("https://[broken") == (None, None)


def test_a_day_counts_only_when_it_is_over() -> None:
    memory = AgentMemory()
    for at in (1.0, 2.0, 3.0):
        memory.learn(at, 1.0, "p")
    assert memory.day_count.weight == 0
    memory.learn(DAY + 1, 1.0, "p")
    assert memory.day_count.weight == 1
    assert math.isclose(math.exp(memory.day_count.mean), 3)


@given(values=st.lists(st.floats(-10, 10), min_size=1, max_size=40))
def test_a_habit_that_never_fades_is_a_plain_average(values: list[float]) -> None:
    habit = Habit()
    for value in values:
        habit.learn(value, fade=1.0)
    mean = sum(values) / len(values)
    assert math.isclose(habit.mean, mean, abs_tol=1e-9)
    assert math.isclose(habit.square, sum((v - mean) ** 2 for v in values), abs_tol=1e-6)


def test_a_habit_forgets() -> None:
    habit = Habit()
    for value in [0.0] * 50 + [1.0] * 500:
        habit.learn(value)
    assert habit.mean > 0.99
    assert abs(habit.distance(1.0, 0.1)) < 0.2 < habit.distance(3.0, 0.1)
    assert math.isnan(Habit().distance(1.0, 0.1))
