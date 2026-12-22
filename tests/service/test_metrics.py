"""The numbers for the dashboards: right, and without a name of anybody."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from prometheus_client import REGISTRY, generate_latest

from tests.service.conftest import AGENT, HELPER, SHOP, Api, spent
from tillkeeper.contracts import PaymentRequest
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.forecast_checks import compare, make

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
    assert await compare(pool, now=datetime.now(UTC) + timedelta(days=9)) == 0


async def test_no_number_names_anybody(model_checks: Checks, pay: Pay) -> None:
    await model_checks.check(AGENT, pay(0.01, task="Buy a secret report"))
    await model_checks.check(HELPER, pay(0.6))
    text = generate_latest().decode()
    for private in ("acme", AGENT.agent, HELPER.agent, SHOP, "seller.example", "report", "ada"):
        assert private not in text.lower().replace("reported", "")
