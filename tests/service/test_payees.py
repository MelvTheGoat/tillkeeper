"""What the service knows about a payee."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.service.conftest import AGENT, HELPER, SHOP, Api
from tillkeeper.contracts import PaymentRequest
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.payees import load_facts, look_up

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]
OTHER = "0x" + "cd" * 20
FACTS = {
    "payee": "0x" + "AB" * 20,
    "first_seen": "2026-01-01T00:00:00Z",
    "buyers": 40,
    "careful_buyers": 12.5,
    "buyers_per_day": 2.0,
    "came_back_share": 0.5,
    "same_price_share": 0.9,
    "until": "2026-12-20T00:00:00Z",
}


async def test_public_facts_raise_the_trust_in_a_payee(pool: Pool, tmp_path: Path) -> None:
    unknown = await look_up(pool, "acme", "research-bot", SHOP)
    assert (unknown.trust, unknown.first_seen, unknown.facts_from) == (33, None, None)
    file = tmp_path / "payees.jsonl"
    file.write_text(json.dumps(FACTS) + "\n" + json.dumps(FACTS | {"payee": OTHER, "buyers": 1}))
    async with pool.acquire() as connection:
        assert await load_facts(connection, file) == 2
        assert await load_facts(connection, file) == 2, "loading again replaces the old facts"
        file.write_text(json.dumps(FACTS | {"buyers": -1}))
        with pytest.raises(ValueError, match="buyers"):
            await load_facts(connection, file)
    known = await look_up(pool, "acme", "research-bot", SHOP.upper().replace("X", "x"))
    assert known.trust > 80
    assert str(known.facts_from) == "2026-12-20"


async def test_the_model_sees_the_public_facts(
    pool: Pool, model_checks: Checks, pay: Pay, tmp_path: Path
) -> None:
    before = await model_checks.preview(AGENT, pay(0.4, payee_source="web_page"))
    file = tmp_path / "payees.jsonl"
    file.write_text(json.dumps(FACTS))
    async with pool.acquire() as connection:
        await load_facts(connection, file)
    after = await model_checks.preview(AGENT, pay(0.4, payee_source="web_page"))
    assert before.risk_score is not None
    assert after.risk_score is not None
    assert after.risk_score < before.risk_score, "an old payee with many buyers is less risky"


async def test_complaints_and_stops_show_in_a_lookup(
    pool: Pool, model_checks: Checks, pay: Pay
) -> None:
    decision = await model_checks.check(AGENT, pay(0.01))
    await model_checks.report(AGENT, decision.decision_id, "not_delivered")
    mine = await look_up(pool, "acme", "research-bot", SHOP)
    assert (mine.paid_by_you, mine.complaints, mine.blocked) == (1, 1, False)
    assert mine.trust < 33
    helper = await look_up(pool, "acme", HELPER.agent, SHOP)
    assert (helper.paid_by_you, helper.complaints) == (0, 1)
    dead = await look_up(pool, "acme", None, "0x000000000000000000000000000000000000dEaD")
    assert dead.blocked


async def test_the_api_answers_about_a_payee(api: Api) -> None:
    payee = await api.http.get(f"/v1/payees?payee={SHOP}", headers=api.agent)
    assert payee.json()["trust"] == 33
    assert (await api.http.get("/v1/payees", headers=api.agent)).status_code == 422
