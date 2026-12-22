"""What the model saw is kept, and matched with what became of the payment."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any

import httpx
import pytest

from tests.service.conftest import AGENT, PERSON, POLICY, Api, TimeMachine
from tillkeeper.contracts import BASE_SEPOLIA, PaymentRequest, Verdict
from tillkeeper.contracts.assets import BASE_SEPOLIA_USDC
from tillkeeper.risk.features import NAMES
from tillkeeper.risk.model import load_model
from tillkeeper.risk.outcomes import Source
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.lessons import FEATURES_ID, Lesson, pack, read_lessons, unpack
from tillkeeper.service.owner import OwnerActions
from tillkeeper.service.refunds import check_refunds
from tillkeeper.service.reviews import (
    look_back,
    open_reviews,
    pick_from_yesterday,
    what_people_said,
)
from tillkeeper.service.settle import EvmChain, Settler, Signed

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]
EVER = datetime(2026, 1, 1, tzinfo=UTC)
WALLET = "0x" + "1" * 40


async def lessons(pool: Pool) -> list[Lesson]:
    async with pool.acquire() as connection:
        return await read_lessons(connection, EVER)


async def bad_reports(pool: Pool, payee: str) -> int:
    memory = json.loads(await pool.fetchval("SELECT memory FROM agent_memory"))
    return int(memory["payees"][payee][-1])


async def test_the_saved_numbers_give_exactly_the_live_score(
    model_checks: Checks, pay: Pay, pool: Pool
) -> None:
    for task in (None, "Buy a report"):
        for _ in range(3):
            decision = await model_checks.check(AGENT, pay(0.02, task=task))
            row = await pool.fetchrow(
                "SELECT * FROM seen WHERE decision_id = $1", decision.decision_id
            )
            assert row is not None
            assert row["features"] == FEATURES_ID
            assert row["model"] == load_model().version
            numbers = unpack(row["numbers"])
            assert [len(some) for some in numbers] == [len(NAMES)] * 2
            assert load_model().chance_of(numbers) == row["chance"]
            assert round(row["chance"], 6) == decision.risk_score
            assert (row["amount"], row["could_lose"] <= 10) == (0.02, True)


async def test_nothing_is_kept_for_a_dry_run_or_without_a_model(
    checks: Checks, model_checks: Checks, pay: Pay, pool: Pool
) -> None:
    await model_checks.preview(AGENT, pay())
    await checks.check(AGENT, pay())
    assert await pool.fetchval("SELECT count(*) FROM seen") == 0


def test_packing_loses_nothing() -> None:
    rows = [[0.1 * n for n in range(len(NAMES))], [float("inf")] * len(NAMES)]
    assert unpack(pack(rows)) == tuple(rows)


async def test_a_persons_answer_becomes_a_lesson(
    model_checks: Checks, pay: Pay, pool: Pool
) -> None:
    for approve in (True, False):
        held = await model_checks.check(AGENT, pay(0.6))
        assert held.decision is Verdict.HOLD
        await model_checks.answer(PERSON, held.decision_id, approve=approve)
    found = [(one.truth.fine, one.truth.source) for one in await lessons(pool)]
    assert found == [(True, Source.PERSON_ANSWERED), (False, Source.PERSON_ANSWERED)]


async def test_a_happy_agent_teaches_nothing_and_a_complaint_does(
    model_checks: Checks, pay: Pay, pool: Pool
) -> None:
    decision = await model_checks.check(AGENT, pay())
    await model_checks.report(AGENT, decision.decision_id, "delivered")
    assert await lessons(pool) == []
    await model_checks.report(AGENT, decision.decision_id, "not_delivered")
    (lesson,) = await lessons(pool)
    assert (lesson.truth.fine, lesson.truth.source) == (False, Source.AGENT_COMPLAINED)
    assert (lesson.owner, lesson.picked_with) == ("acme", None)


async def test_numbers_from_an_older_list_are_left_out(
    model_checks: Checks, pay: Pay, pool: Pool
) -> None:
    decision = await model_checks.check(AGENT, pay())
    await look_back(pool, PERSON, decision.decision_id, fine=True)
    assert len(await lessons(pool)) == 1
    await pool.execute("UPDATE seen SET features = 'older'")
    assert await lessons(pool) == []


async def paid(checks: Checks, pay: Pay, pool: Pool, times: int) -> list[str]:
    """Make payments that were settled yesterday at noon."""
    ids = [(await checks.check(AGENT, pay(0.01))).decision_id for _ in range(times)]
    noon = datetime.now(UTC).replace(hour=12, minute=0) - timedelta(days=1)
    await pool.execute("UPDATE ledger SET state = 'spent', spent_at = $1", noon)
    return ids


def later() -> datetime:
    return datetime.now(UTC).replace(hour=2)


async def test_a_few_paid_payments_are_picked_once_a_day(
    model_checks: Checks, owner: OwnerActions, pay: Pay, pool: Pool
) -> None:
    await owner.set_policy(PERSON, POLICY + "[reviews]\npayments_a_week = 14")
    ids = await paid(model_checks, pay, pool, 8)
    count = await pick_from_yesterday(pool, now=later())
    picked = await pool.fetch("SELECT * FROM reviews")
    assert count == len(picked) <= 8
    assert {row["chance"] for row in picked} <= {14 / 7 / 8}
    assert {row["decision_id"] for row in picked} <= set(ids)
    assert await pool.fetchval("SELECT payments FROM review_days") == 8
    assert await pick_from_yesterday(pool, now=later()) == 0, "this day is done"


async def test_all_are_picked_if_there_are_few(model_checks: Checks, pay: Pay, pool: Pool) -> None:
    await pool.execute("UPDATE policies SET text = text || $1", "[reviews]\npayments_a_week = 70")
    await paid(model_checks, pay, pool, 3)
    assert await pick_from_yesterday(pool, now=later()) == 3
    assert {row["chance"] for row in await pool.fetch("SELECT chance FROM reviews")} == {1.0}


async def test_an_owner_can_turn_it_off(
    model_checks: Checks, owner: OwnerActions, pay: Pay, pool: Pool
) -> None:
    await owner.set_policy(PERSON, POLICY + "[reviews]\npayments_a_week = 0")
    await paid(model_checks, pay, pool, 3)
    assert await pick_from_yesterday(pool, now=later()) == 0


async def test_the_share_of_wrong_payments_counts_each_day_by_its_size(pool: Pool) -> None:
    """One day had 100 payments and one had 10, and we asked about 2 on each."""
    for n in range(4):
        name, chance = f"dec_{n}", 0.02 if n < 2 else 0.2
        await pool.execute(
            "INSERT INTO decisions VALUES"
            " ($1, 'acme', 'a', $1, '', '{}'::jsonb, '', '{}'::jsonb, 'allow', now())",
            name,
        )
        await pool.execute(
            "INSERT INTO reviews VALUES ($1, 'acme', now(), $2, $3, 'ada', now())",
            *(name, chance, n != 3),
        )
    async with pool.acquire() as connection:
        said = await what_people_said(connection, EVER)
    assert (said.answers, said.wrong) == (4, 1)
    assert said.share_wrong == pytest.approx(5 / 110)


async def test_looking_back_through_the_api(api: Api, pay: Pay, pool: Pool) -> None:
    async def say(decision_id: str, *, fine: bool, who: dict[str, str] | None = None) -> int:
        path = f"/v1/decisions/{decision_id}/review"
        reply = await api.http.post(path, json={"fine": fine}, headers=who or api.person)
        return reply.status_code

    request = pay(0.01, task="Buy a report")
    body = request.model_dump(mode="json", exclude_none=True)
    made = (await api.http.post("/v1/checks", json=body, headers=api.agent)).json()
    name = made["decision_id"]
    await pool.execute("INSERT INTO reviews VALUES ($1, 'acme', now(), 0.5)", name)
    listed = (await api.http.get("/v1/reviews", headers=api.person)).json()
    assert [(r["decision"]["decision_id"], r["request"]["task"]) for r in listed] == [
        (name, "Buy a report")
    ]
    assert "approval_token" not in {k for k, v in listed[0]["decision"].items() if v}

    assert await say(name, fine=False, who=api.agent) == 403, "an agent may not judge itself"
    assert await say("dec_" + "0" * 24, fine=False) == 404
    assert await bad_reports(pool, request.payee) == 0
    assert await say(name, fine=False) == 204
    assert await say(name, fine=False) == 204
    assert await bad_reports(pool, request.payee) == 1, "saying it twice counts once"
    assert (await api.http.get("/v1/reviews", headers=api.person)).json() == []
    row = await pool.fetchrow("SELECT * FROM reviews")
    assert row is not None
    assert (row["chance"], row["fine"], row["answered_by"]) == (0.5, False, "ada")
    (lesson,) = await lessons(pool)
    assert (lesson.truth.source, lesson.picked_with) == (Source.PERSON_LOOKED_BACK, 0.5)


async def test_a_waiting_payment_needs_an_answer_and_not_a_review(
    api: Api, model_checks: Checks, pay: Pay
) -> None:
    held = await model_checks.check(AGENT, pay(0.6))
    path = f"/v1/decisions/{held.decision_id}/review"
    reply = await api.http.post(path, json={"fine": True}, headers=api.person)
    assert reply.status_code == 422


async def test_open_reviews_close_after_a_month(model_checks: Checks, pay: Pay, pool: Pool) -> None:
    decision = await model_checks.check(AGENT, pay())
    await pool.execute(
        "INSERT INTO reviews VALUES ($1, 'acme', now() - interval '31 days', 0.5)",
        decision.decision_id,
    )
    assert await open_reviews(pool, "acme") == []


@dataclass
class Books:
    """Pretends to be the signer and the chain."""

    transfers: list[str]
    asked: list[dict[str, Any]] = field(default_factory=list)

    async def look_up(self, owner: str, token_id: str) -> Signed:
        return Signed(True, WALLET, BASE_SEPOLIA_USDC, BASE_SEPOLIA, "0x" + "3" * 64, 1)

    async def was_paid(self, signed: Signed) -> bool:
        return True

    async def find_transfers(self, **wanted: Any) -> list[str]:
        self.asked.append(wanted)
        return self.transfers


async def test_a_refund_counts_only_if_the_chain_shows_it(
    model_checks: Checks, pay: Pay, pool: Pool, time_passes: TimeMachine
) -> None:
    books = Books([])
    ids = [(await model_checks.check(AGENT, pay(0.01))).decision_id for _ in range(2)]
    await time_passes(timedelta(minutes=10))
    assert await Settler(pool, books, books).run_once() == 2
    for name in ids:
        await model_checks.report(AGENT, name, "refunded")
    assert await check_refunds(pool, books, books) == 0
    assert {one.truth.source for one in await lessons(pool)} == {Source.AGENT_COMPLAINED}
    assert await check_refunds(pool, books, books) == 0
    assert len(books.asked) == 2, "each payment waits before the next look"
    assert books.asked[0]["sender"] == pay().payee
    assert (books.asked[0]["receiver"], books.asked[0]["least"]) == (WALLET, 10_000)

    books.transfers.append("0xaa/1")
    in_a_while = datetime.now(UTC) + timedelta(hours=7)
    assert await check_refunds(pool, books, books, now=in_a_while) == 1, "one transfer, one refund"
    sources = sorted(one.truth.source for one in await lessons(pool))
    assert sources == [Source.AGENT_COMPLAINED, Source.MONEY_CAME_BACK]


async def test_the_search_goes_back_to_the_payment_and_no_further() -> None:
    """A block every 2 seconds, and a payment 3 hours ago."""
    latest, now, areas = 50_000, int(datetime.now(UTC).timestamp()), []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        method, params = body["method"], body["params"]
        if method == "eth_blockNumber":
            result: Any = hex(latest)
        elif method == "eth_getBlockByNumber":
            result = {"timestamp": hex(now - 2 * (latest - int(params[0], 16)))}
        else:
            areas.append(params[0])
            log = {"transactionHash": "0xaa", "logIndex": "0x1", "data": hex(500)}
            result = [log, log | {"logIndex": "0x2", "data": hex(499)}] if len(areas) == 2 else []
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": result})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        found = await EvmChain(http, {BASE_SEPOLIA: "http://node"}).find_transfers(
            network=BASE_SEPOLIA,
            asset=BASE_SEPOLIA_USDC,
            sender="0x" + "AB" * 20,
            receiver=WALLET,
            least=500,
            since=datetime.now(UTC) - timedelta(hours=3),
        )
    assert found == ["0xaa/1"]
    ranges = [(int(area["fromBlock"], 16), int(area["toBlock"], 16)) for area in areas]
    assert ranges[0][0] <= latest - 3 * 1800
    assert ranges[0][0] > latest - 3 * 1800 - 8_000
    assert ranges[-1][1] == latest
    assert all(before[1] + 1 == after[0] for before, after in pairwise(ranges))
    assert areas[0]["topics"][1:] == ["0x" + ("ab" * 20).zfill(64), "0x" + WALLET[2:].zfill(64)]
