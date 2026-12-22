"""The numbers for the dashboards: right, and without a name of anybody."""

import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from prometheus_client import REGISTRY, generate_latest

from tests.service.conftest import AGENT, HELPER, PERSON, SHOP, Api, spent
from tillkeeper.contracts import PaymentRequest
from tillkeeper.risk.model import load_model
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.forecast_checks import compare, make
from tillkeeper.service.reviews import look_back
from tillkeeper.service.state import look, look_closely

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]


def value(name: str, **labels: str) -> float:
    found = REGISTRY.get_sample_value(f"tillkeeper_{name}", labels)
    return 0.0 if found is None else found


async def test_requests_and_answers_are_counted(api: Api, pay: Pay) -> None:
    def seen() -> list[float]:
        return [
            value("request_seconds_count", path="/v1/checks", status="200"),
            value("request_seconds_count", path="/v1/decisions/{decision_id}", status="404"),
            value("request_seconds_count", path="other", status="404"),
            value("checks_total", answer="allow", scored_by="model"),
            value("checks_total", answer="hold", scored_by="model"),
            value("reasons_total", reason="needs_approval"),
        ]

    before = seen()
    cheap = pay(0.01).model_dump(mode="json", exclude_none=True)
    for body in (cheap, cheap, pay(0.6).model_dump(mode="json", exclude_none=True)):
        await api.http.post("/v1/checks", json=body, headers=api.agent)
    await api.http.get(f"/v1/decisions/dec_{'0' * 24}", headers=api.agent)
    await api.http.get("/wp-admin.php")
    after = [new - old for new, old in zip(seen(), before, strict=True)]
    assert after == [3, 1, 1, 1, 1, 1], "a retry is a request, but not a new check"


async def test_the_state_of_the_money_and_the_questions(
    model_checks: Checks, pay: Pay, pool: Pool
) -> None:
    await model_checks.check(AGENT, pay(0.01))
    held = [(await model_checks.check(AGENT, pay(0.6))).decision_id for _ in range(3)]
    await model_checks.answer(PERSON, held[0], approve=False)
    blocked = await model_checks.check(AGENT, pay(5))
    await spent(pool, 0.1, 0.25)
    await look(pool)
    assert blocked.decision == "block"
    assert [value("payments_last_day", answer=a) for a in ("allow", "hold", "block")] == [2, 2, 2]
    assert value("money_last_day", currency="USD", state="set_aside") == pytest.approx(0.01)
    assert value("money_last_day", currency="USD", state="waiting") == pytest.approx(1.2)
    assert value("money_last_day", currency="USD", state="stopped") == pytest.approx(5.6)
    assert value("questions_waiting") == 2
    assert value("questions_last_day", answer="refused") == 1
    assert value("live_model", version=load_model().version) == 1
    assert 0 < value("model_chance") < 1
    assert value("sanctions_list_age_seconds") == math.inf, "no list was ever loaded"
    assert value("unsettled_seconds") == 0
    await pool.execute(
        "UPDATE ledger SET settle_by = now() - interval '1 hour', token_expires_at ="
        " now() - interval '2 hours' WHERE state = 'held'"
    )
    await look(pool)
    assert value("unsettled_seconds") == pytest.approx(3600, abs=60)


async def test_reviews_and_drift(model_checks: Checks, pay: Pay, pool: Pool) -> None:
    decision = await model_checks.check(AGENT, pay())
    await look_closely(pool)
    assert math.isnan(value("wrong_share"))
    await pool.execute("INSERT INTO reviews VALUES ($1, 'acme', now(), 0.5)", decision.decision_id)
    await look_back(pool, PERSON, decision.decision_id, fine=False)
    copy = (
        "INSERT INTO decisions SELECT d.decision_id || n, owner, agent, d.retry_key || n,"
        " request_hash, request, resource_hash, answer, verdict, now() FROM decisions d,"
        " generate_series(1, 300) n"
    )
    await pool.execute(copy)
    await pool.execute(
        "INSERT INTO seen SELECT d.decision_id,"
        " now() - CASE WHEN random() < 0.5 THEN interval '3 days' ELSE interval '1 hour' END,"
        " s.features, s.numbers, s.amount, s.could_lose, s.model, s.chance"
        " FROM decisions d, seen s WHERE d.decision_id <> s.decision_id"
    )
    await look_closely(pool)
    assert value("wrong_share") == 1
    assert value("reviews", answer="wrong") == 1
    assert value("drift", number="amount") == 0, "all payments are the same"


async def test_a_forecast_is_compared_with_what_was_spent(pool: Pool) -> None:
    for days_ago in range(1, 20):
        await spent(pool, days_ago + 0.5, 1.0)
        await spent(pool, days_ago + 0.5, 0.5, "search-helper", "research-bot")
    assert await make(pool) == 2
    assert await make(pool) == 0, "one a day is enough"
    assert await compare(pool) == 0, "the day is not over"
    await pool.execute("UPDATE forecast_checks SET made_at = made_at - interval '25 hours'")
    await spent(pool, 0.5, 1.25)
    await spent(pool, 0.4, 0.25, "search-helper", "research-bot")
    assert await compare(pool) == 2
    rows = await pool.fetch("SELECT agent, spent FROM forecast_checks ORDER BY agent")
    assert [tuple(row) for row in rows] == [("research-bot", 1.5), ("search-helper", 0.25)]
    await look_closely(pool)
    assert value("forecasts") == 2
    assert 0 <= value("forecast_inside") <= 1
    assert value("forecast_error") >= 0
    assert await compare(pool, now=datetime.now(UTC) + timedelta(days=9)) == 0


async def test_no_number_names_anybody(model_checks: Checks, pay: Pay, pool: Pool) -> None:
    await model_checks.check(AGENT, pay(0.01, task="Buy a secret report"))
    await model_checks.check(HELPER, pay(0.6))
    await look(pool)
    await look_closely(pool)
    text = generate_latest().decode()
    for private in ("acme", AGENT.agent, HELPER.agent, SHOP, "seller.example", "report", "ada"):
        assert private not in text.lower().replace("reported", "")
