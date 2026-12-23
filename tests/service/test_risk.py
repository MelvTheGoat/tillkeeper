"""The risk model inside the live service."""

import json
import math
import random
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from tillkeeper_research.books import Books
from tillkeeper_research.watch import Watcher

from tests.risk.test_model import simple_model
from tests.service.conftest import AGENT, PERSON, POLICY, Api
from tillkeeper.contracts import PaymentRequest, ReasonCode, Verdict, read_policy
from tillkeeper.contracts.decision import ScoredBy
from tillkeeper.replay import Past
from tillkeeper.risk.features import read_features
from tillkeeper.risk.memory import AgentMemory, Asked
from tillkeeper.risk.model import RiskModel, load_model, read_model
from tillkeeper.service import risk
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.owner import OwnerActions

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]
NOON = datetime(2026, 12, 1, 12, tzinfo=UTC)
SHOP, OTHER = "0x" + "c1" * 20, "0x" + "c2" * 20


@pytest.fixture
def model() -> RiskModel:
    """A model that finds a new payee on a known site odd, and a price above the quote as well.

    With the budget of the test policy, one of them is worth a question. Both together are not.
    """
    return read_model(simple_model(scale=[[0.0, -6.0], [1.0, 0.0], [2.0, 2.0]]))


@pytest.fixture
def judged(pool: Pool, token_key: Ed25519PrivateKey, model: RiskModel) -> Checks:
    """Return the check with that model."""
    return Checks(pool, token_key, model)


async def _memory(pool: Pool) -> AgentMemory | None:
    text = await pool.fetchval("SELECT memory FROM agent_memory WHERE agent = 'research-bot'")
    return None if text is None else AgentMemory.load(json.loads(text))


async def test_the_model_adds_a_score_an_expected_loss_and_reasons(
    judged: Checks, pay: Pay
) -> None:
    fine = await judged.check(AGENT, pay(0.02, payee=SHOP))
    assert (fine.decision, fine.scored_by) == (Verdict.ALLOW, ScoredBy.MODEL)
    assert fine.risk_score is not None
    assert fine.expected_loss is not None
    assert math.isclose(float(fine.expected_loss), 0.02 * fine.risk_score, abs_tol=1e-6)
    moved = await judged.check(AGENT, pay(0.02, payee=OTHER))
    assert moved.decision is Verdict.HOLD
    assert [r.code for r in moved.reasons] == [ReasonCode.PAYEE_CHANGED]
    assert moved.risk_score is not None
    assert moved.risk_score > fine.risk_score
    third = "0x" + "c3" * 20
    dearer = await judged.check(AGENT, pay(0.02, payee=third, quoted_amount="10000"))
    assert dearer.decision is Verdict.BLOCK


async def test_the_largest_sum_that_can_be_written_is_blocked(judged: Checks, pay: Pay) -> None:
    """The expected loss of such a payment does not fit the format either."""
    decision = await judged.check(AGENT, pay(amount="9" * 31))
    assert decision.decision is Verdict.BLOCK
    assert decision.expected_loss is not None


async def test_only_payments_that_are_let_through_are_remembered(
    judged: Checks, pay: Pay, pool: Pool
) -> None:
    assert await _memory(pool) is None
    await judged.check(AGENT, pay(5.0, payee=SHOP))  # Over the limit, so blocked.
    assert await _memory(pool) is None
    await judged.check(AGENT, pay(0.02, payee=SHOP))
    held = await judged.check(AGENT, pay(0.02, payee=OTHER))
    memory = await _memory(pool)
    assert memory is not None
    assert (memory.count, set(memory.payees)) == (1, {SHOP})

    approved = await judged.answer(PERSON, held.decision_id, approve=True)
    assert approved.decision is Verdict.ALLOW, "a person has the last word on a hold"
    memory = await _memory(pool)
    assert memory is not None
    assert set(memory.payees) == {SHOP, OTHER}
    again = await judged.check(AGENT, pay(0.02, payee=OTHER))
    assert again.decision is Verdict.ALLOW


async def test_the_same_retry_key_is_remembered_once(judged: Checks, pay: Pay, pool: Pool) -> None:
    request = pay(0.02)
    for _ in range(3):
        await judged.check(AGENT, request)
    memory = await _memory(pool)
    assert memory is not None
    assert memory.count == 1


async def test_a_dry_run_is_scored_but_not_remembered(judged: Checks, pay: Pay, pool: Pool) -> None:
    preview = await judged.preview(AGENT, pay(0.02))
    assert preview.scored_by is ScoredBy.MODEL
    assert await _memory(pool) is None


async def test_an_agents_complaint_is_remembered(judged: Checks, pay: Pay, pool: Pool) -> None:
    decision = await judged.check(AGENT, pay(0.02, payee=SHOP))
    for _ in range(3):  # Saying it again changes nothing.
        await judged.report(AGENT, decision.decision_id, "not_delivered")
    memory = await _memory(pool)
    assert memory is not None
    assert memory.payees[SHOP].bad == 1


async def test_a_broken_model_leaves_the_rules_in_charge(
    pool: Pool, token_key: Ed25519PrivateKey, pay: Pay, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any) -> None:
        raise RuntimeError("no")

    monkeypatch.setattr(RiskModel, "judge", broken)
    checks = Checks(pool, token_key, read_model(simple_model()))
    fine = await checks.check(AGENT, pay(0.02))
    assert (fine.decision, fine.scored_by) == (Verdict.ALLOW, ScoredBy.RULES)
    assert fine.risk_score is None
    too_much = await checks.check(AGENT, pay(5.0))
    assert too_much.decision is Verdict.BLOCK


async def test_an_owner_can_let_the_model_only_watch(
    judged: Checks, owner: OwnerActions, pay: Pay
) -> None:
    await owner.set_policy(PERSON, POLICY.replace("[agents", "[risk]\nact = false\n[agents", 1))
    await judged.check(AGENT, pay(0.02, payee=SHOP))
    moved = await judged.check(AGENT, pay(0.02, payee=OTHER))
    assert (moved.decision, moved.scored_by) == (Verdict.ALLOW, ScoredBy.MODEL)
    assert moved.risk_score is not None


async def test_the_api_uses_the_trained_model(api: Api, payment: dict[str, Any]) -> None:
    reply = (await api.http.post("/v1/checks", json=payment, headers=api.agent)).json()
    assert reply["scored_by"] == "model"
    assert 0 <= reply["risk_score"] <= 1


async def test_a_new_agent_can_start_to_buy(
    pool: Pool, token_key: Ed25519PrivateKey, pay: Pay
) -> None:
    """The trained model must not hold everything that it sees for the first time."""
    checks = Checks(pool, token_key, load_model())
    for n in range(10):
        request = pay(0.01, payee=f"0x{n + 1:040x}", resource=f"https://shop-{n}.example/data")
        decision = await checks.check(AGENT, request)
        assert decision.decision is Verdict.ALLOW, (n, decision.reasons)


@pytest.mark.parametrize("seed", range(3))
async def test_live_and_training_see_the_same_numbers(pool: Pool, pay: Pay, seed: int) -> None:
    """The live service reads its database. Training goes through past payments in order."""
    rng = random.Random(seed)  # noqa: S311 - only picks test payments
    policy = read_policy(POLICY)
    owners = [f"owner-{n}" for n in range(6)]
    watcher = Watcher(Books(), dict.fromkeys(owners, policy))
    async with pool.acquire() as connection:
        await connection.executemany("INSERT INTO owners VALUES ($1)", [(o,) for o in owners])
        monkey = pytest.MonkeyPatch()
        monkey.setattr(risk, "MANY_OWNERS", len(owners))
        at = NOON
        for _ in range(150):
            at += timedelta(seconds=rng.expovariate(1 / 900))
            shop = rng.randrange(8)
            request = pay(
                rng.choice((0.01, 0.012, 0.2, 0.45)),
                owner=rng.choice(owners),
                agent=rng.choice(("research-bot", "search-helper")),
                payee=f"0x{shop:040x}",
                resource=f"https://shop-{shop}.example/{rng.randrange(2)}",
                quoted_amount=rng.choice((None, "10000")),
                payee_source=rng.choice(("user", "tool_result", "unknown")),
            )
            place = rng.choice(("here", "there", None))
            past = Past(at, request.agent, request, place=place)
            live = await risk.look(connection, request, policy, at, place)
            assert live is not None
            assert _same(live, watcher.look(past))
            if rng.random() < 0.8:
                await risk.learn(connection, live)
                watcher.learn(past)
            if rng.random() < 0.2:
                await risk.hear(connection, request.owner, request.agent, request.payee, "refunded")
                watcher.memories[request.owner, request.agent].hear(request.payee, "refunded")
        monkey.undo()


def _same(a: Asked, b: Asked) -> bool:
    return str(read_features(*a)) == str(read_features(*b)) and a[2] == b[2]


async def test_a_few_owners_say_nothing_about_a_payee(pool: Pool, pay: Pay) -> None:
    async with pool.acquire() as connection:
        asked = await risk.look(connection, pay(0.01), read_policy(POLICY), NOON, None)
    assert asked is not None
    assert asked[2].payee.others is None


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("203.0.113.7", "203.0.200.9", True),
        ("203.0.113.7", "203.1.113.7", False),
        ("2001:db8::1", "2001:db8:ffff::1", True),
        ("2001:db8::1", "2001:db9::1", False),
    ],
)
async def test_a_place_is_a_fingerprint_of_a_network(a: str, b: str, same: bool) -> None:
    first, second = risk.place_of(a), risk.place_of(b)
    assert first is not None
    assert a not in first
    assert (first == second) is same
    assert risk.place_of(None) is risk.place_of("testclient") is None


async def test_the_place_is_kept_for_payments_that_wait(
    judged: Checks, pay: Pay, pool: Pool
) -> None:
    here = replace(AGENT, place="here")
    held = await judged.check(here, pay(0.8))
    await judged.answer(PERSON, held.decision_id, approve=True)
    memory = await _memory(pool)
    assert memory is not None
    assert set(memory.places) == {"here"}
