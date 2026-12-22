"""A new model runs in silence, takes over only if it passes every test, and one step goes back."""

import asyncio
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest

from tests.service.conftest import AGENT, PERSON
from tillkeeper.contracts import PaymentRequest, Verdict
from tillkeeper.risk.model import CURRENT, load_model
from tillkeeper.service import models
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.models import (
    FULL_SILENT_RUN,
    NotReady,
    add_silent,
    keep_current,
    live_version,
    load_live,
    promote,
    roll_back,
    score_in_silence,
)
from tillkeeper.service.reviews import look_back

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]
GOOD = {"gates": [{"name": "new attacks", "passed": True, "says": "It finds enough."}]}
SHIPPED = load_model().version


def model_file(version: str, chance: str = "same") -> str:
    """Return the model that we ship under another name. It may call everything safe or risky."""
    data = json.loads(CURRENT.read_text())
    if chance != "same":
        odds = {"safe": -20.0, "risky": 20.0}[chance]
        data["scale"] = [[-1000.0, odds], [1000.0, odds]]
    return json.dumps(data | {"version": version})


async def live(pool: Pool) -> str:
    async with pool.acquire() as connection:
        return (await load_live(connection)).version


@pytest.fixture
def few_are_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models, "FEWEST_PAYMENTS", 5)
    monkeypatch.setattr(models, "FEWEST_KNOWN", 2)


async def run_silently(pool: Pool, checks: Checks, pay: Pay, *, week: bool = True) -> list[str]:
    ids = [(await checks.check(AGENT, pay(0.01))).decision_id for _ in range(5)]
    assert await score_in_silence(pool) == 5
    assert await score_in_silence(pool) == 0, "each payment is judged once"
    if week:
        await pool.execute("UPDATE models SET made_at = made_at - $1::interval", FULL_SILENT_RUN)
    return ids


async def test_the_silent_model_changes_no_answer(
    pool: Pool, model_checks: Checks, pay: Pay
) -> None:
    await add_silent(pool, model_file("2", "risky"), GOOD)
    ids = await run_silently(pool, model_checks, pay)
    assert await live(pool) == SHIPPED
    rows = await pool.fetch("SELECT * FROM silent_answers")
    assert {row["decision_id"] for row in rows} == set(ids)
    assert {row["answer"] for row in rows} == {"block"}, "it would stop every one"
    assert {row["live_answer"] for row in rows} == {"allow"}
    assert {d["verdict"] for d in await pool.fetch("SELECT verdict FROM decisions")} == {"allow"}


async def test_the_same_model_gives_the_same_chance_in_silence(
    pool: Pool, model_checks: Checks, pay: Pay
) -> None:
    await add_silent(pool, model_file("2"), GOOD)
    await run_silently(pool, model_checks, pay)
    for row in await pool.fetch("SELECT * FROM silent_answers"):
        assert (row["chance"], row["answer"]) == (row["live_chance"], row["live_answer"])


@pytest.mark.usefixtures("few_are_enough")
async def test_take_over_and_go_back(pool: Pool, model_checks: Checks, pay: Pay) -> None:
    await add_silent(pool, model_file("2"), GOOD)
    await run_silently(pool, model_checks, pay)
    await promote(pool, "2", "person:ada")
    assert await live(pool) == "2"

    await add_silent(pool, model_file("3"), GOOD)
    await run_silently(pool, model_checks, pay)
    await promote(pool, "3", "person:ada")
    assert await live(pool) == "3"

    assert await roll_back(pool, "person:ada") == "2"
    assert await live(pool) == "2"
    assert await roll_back(pool, "person:ada") == SHIPPED
    assert await live(pool) == SHIPPED
    with pytest.raises(NotReady, match="none before it"):
        await roll_back(pool, "person:ada")
    with pytest.raises(NotReady, match="Only a silent model"):
        await promote(pool, "3", "person:ada")
    log = await pool.fetch("SELECT version, why, actor FROM model_changes ORDER BY change_id")
    assert [(row["version"], row["why"]) for row in log] == [
        ("2", "took over"),
        ("3", "took over"),
        ("2", "rolled back"),
        (None, "rolled back"),
    ]


async def refused_because(pool: Pool, version: str, why: str) -> None:
    with pytest.raises(NotReady, match=why):
        await promote(pool, version, "person:ada")
    assert await live(pool) == SHIPPED


@pytest.mark.usefixtures("few_are_enough")
@pytest.mark.parametrize(
    ("report", "why"),
    [
        ({}, "no test results"),
        ({"gates": [{"name": "new attacks", "passed": False, "says": "Too few."}]}, "Too few"),
        ({"gates": [{"name": "new attacks", "passed": "yes", "says": "Odd."}]}, "Odd"),
    ],
)
async def test_a_model_that_failed_in_training_never_takes_over(
    pool: Pool, model_checks: Checks, pay: Pay, report: dict[str, Any], why: str
) -> None:
    await add_silent(pool, model_file("2"), report)
    await run_silently(pool, model_checks, pay)
    await refused_because(pool, "2", why)


@pytest.mark.usefixtures("few_are_enough")
async def test_a_model_needs_a_whole_week(pool: Pool, model_checks: Checks, pay: Pay) -> None:
    await add_silent(pool, model_file("2"), GOOD)
    await run_silently(pool, model_checks, pay, week=False)
    await refused_because(pool, "2", "silent run: It ran for 0.0 days on 5 payments")


async def test_a_model_needs_enough_payments(pool: Pool, model_checks: Checks, pay: Pay) -> None:
    await add_silent(pool, model_file("2"), GOOD)
    await run_silently(pool, model_checks, pay)
    await refused_because(pool, "2", "on 5 payments. It needs 7 days and 1000 payments")


@pytest.mark.usefixtures("few_are_enough")
async def test_a_model_that_stops_much_more_stays_silent(
    pool: Pool, model_checks: Checks, pay: Pay
) -> None:
    await add_silent(pool, model_file("2", "risky"), GOOD)
    await run_silently(pool, model_checks, pay)
    await refused_because(pool, "2", "It would stop 100.00% of the payments")


@pytest.mark.usefixtures("few_are_enough")
async def test_a_model_that_would_have_lost_more_stays_silent(
    pool: Pool, model_checks: Checks, pay: Pay
) -> None:
    """The live model stopped a bad payment, and the new one would have let it through."""
    await add_silent(pool, model_file("2", "safe"), GOOD)
    ids = await run_silently(pool, model_checks, pay)
    for name in ids[:2]:
        await look_back(pool, PERSON, name, fine=False)
    await pool.execute(
        "UPDATE silent_answers SET live_answer = $1 WHERE decision_id = $2",
        Verdict.BLOCK.value,
        ids[0],
    )
    await refused_because(pool, "2", "known outcomes: On 2 payments that we know the truth about")


async def test_a_newer_model_replaces_the_one_that_still_waits(pool: Pool) -> None:
    await add_silent(pool, model_file("2"), GOOD)
    await add_silent(pool, model_file("3"), GOOD)
    states = await pool.fetch("SELECT version, state FROM models ORDER BY version")
    assert [tuple(row) for row in states] == [("2", "refused"), ("3", "silent")]
    for taken in ("3", SHIPPED):
        with pytest.raises(NotReady, match="already"):
            await add_silent(pool, model_file(taken), GOOD)


async def test_a_broken_file_is_refused(pool: Pool) -> None:
    broken = json.loads(model_file("2")) | {"features": ["amount"]}
    with pytest.raises(ValueError, match="other features"):
        await add_silent(pool, json.dumps(broken), GOOD)


@pytest.mark.usefixtures("few_are_enough")
async def test_running_servers_switch_by_themselves(
    pool: Pool, model_checks: Checks, pay: Pay
) -> None:
    used = []
    watching = asyncio.create_task(keep_current(pool, lambda m: used.append(m.version), pause=0.01))

    async def wait_for(count: int) -> None:
        async with asyncio.timeout(5):
            while len(used) < count:
                await asyncio.sleep(0.01)

    await wait_for(1)
    await add_silent(pool, model_file("2"), GOOD)
    await run_silently(pool, model_checks, pay)
    await promote(pool, "2", "person:ada")
    await wait_for(2)
    await roll_back(pool, "person:ada")
    await wait_for(3)
    watching.cancel()
    assert used == [SHIPPED, "2", SHIPPED]


@pytest.mark.usefixtures("few_are_enough")
async def test_a_model_that_no_longer_fits_is_replaced_by_the_one_we_ship(
    pool: Pool, model_checks: Checks, pay: Pay
) -> None:
    await add_silent(pool, model_file("2"), GOOD)
    await run_silently(pool, model_checks, pay)
    await promote(pool, "2", "person:ada")
    await pool.execute("UPDATE models SET file = '{}'")
    async with pool.acquire() as connection:
        assert await live_version(connection) == "2"
    assert await live(pool) == SHIPPED


async def test_the_decision_notes_which_model_was_asked(
    pool: Pool, model_checks: Checks, pay: Pay
) -> None:
    model_checks.use(models.parse(model_file("2")))
    await model_checks.check(AGENT, pay())
    assert await pool.fetchval("SELECT model FROM seen") == "2"


async def test_old_payments_are_not_judged_in_silence(
    pool: Pool, model_checks: Checks, pay: Pay
) -> None:
    await model_checks.check(AGENT, pay())
    await asyncio.sleep(0.01)
    await add_silent(pool, model_file("2"), GOOD)
    assert await score_in_silence(pool) == 0
    assert timedelta(days=1) < FULL_SILENT_RUN
