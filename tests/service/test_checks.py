"""Rules, holds, approvals and retries."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import pytest

from tests.service.conftest import AGENT, HELPER, PERSON, POLICY, TimeMachine
from tillkeeper.contracts import (
    Decision,
    ErrorCode,
    NextAction,
    PaymentRequest,
    ReasonCode,
    TillkeeperError,
    Verdict,
    read_token,
)
from tillkeeper.contracts.token import hash_resource
from tillkeeper.service import budget
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Connection, Pool
from tillkeeper.service.owner import OwnerActions, Stop, StopKind

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]
DEAD = "0x000000000000000000000000000000000000dead"


def codes(decision: Decision) -> set[ReasonCode]:
    return {reason.code for reason in decision.reasons}


async def test_a_small_payment_is_allowed_with_a_token(
    checks: Checks, pay: Pay, token_key: Any
) -> None:
    request = pay(0.0125)
    decision = await checks.check(AGENT, request)
    assert decision.decision is Verdict.ALLOW
    assert decision.amount_shown == "0.0125 USDC"
    assert decision.risk_score is None
    assert [(b.applies_to, str(b.left)) for b in decision.budget_left] == [
        ("agent", "2.9875"),
        ("owner", "9.9875"),
    ]
    assert decision.approval_token is not None
    token = read_token(decision.approval_token, token_key.public_key(), datetime.now(UTC))
    assert (token.payee, token.amount) == (request.payee, 12500)
    assert token.resource_hash == hash_resource(request.resource)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"payee": DEAD}, ReasonCode.PAYEE_BLOCKED),
        ({"agent": "other-bot"}, ReasonCode.IDENTITY_MISMATCH),
        ({"owner": "other"}, ReasonCode.IDENTITY_MISMATCH),
        ({"parent_agent": "someone"}, ReasonCode.IDENTITY_MISMATCH),
        ({"asset": "0x" + "12" * 20}, ReasonCode.ASSET_NOT_ALLOWED),
        ({"network": "eip155:8453"}, ReasonCode.ASSET_NOT_ALLOWED),
        ({"network": "card", "asset": "USD", "payee": "shop"}, ReasonCode.ASSET_NOT_ALLOWED),
        ({"expires_at": "2020-01-01T00:00:00Z"}, ReasonCode.OFFER_EXPIRED),
        ({"note": "my key is 0x" + "4c" * 32}, ReasonCode.SECRET_IN_PAYMENT),
        ({"resource": "https://a.example/?api_key=abcdefgh1234"}, ReasonCode.SECRET_IN_PAYMENT),
    ],
)
async def test_exact_rules_block(
    checks: Checks, pay: Pay, changes: dict[str, Any], reason: ReasonCode
) -> None:
    decision = await checks.check(AGENT, pay(**changes))
    assert decision.decision is Verdict.BLOCK
    assert reason in codes(decision)
    assert decision.next_step.action is NextAction.STOP
    assert decision.approval_token is None


async def test_a_payment_over_the_limit_can_ask_for_a_lower_price(checks: Checks, pay: Pay) -> None:
    decision = await checks.check(AGENT, pay(1.5))
    assert codes(decision) == {ReasonCode.OVER_PAYMENT_LIMIT, ReasonCode.NEEDS_APPROVAL}
    assert decision.next_step.action is NextAction.ASK_LOWER_PRICE
    assert decision.next_step.max_amount == 1_000_000


async def test_a_lower_price_does_not_help_a_blocked_payee(checks: Checks, pay: Pay) -> None:
    decision = await checks.check(AGENT, pay(1.5, payee=DEAD))
    assert decision.next_step.action is NextAction.STOP


async def test_a_transaction_id_in_an_address_is_not_a_secret(checks: Checks, pay: Pay) -> None:
    request = pay(resource="https://chain.example/tx/0x" + "4c" * 32)
    assert (await checks.check(AGENT, request)).decision is Verdict.ALLOW


async def test_secrets_are_not_stored(checks: Checks, pay: Pay, pool: Pool) -> None:
    secret, email = "0x" + "4c" * 32, "ada@example.com"
    await checks.check(AGENT, pay(note=f"key {secret}", task=f"write to {email}"))
    for table in ("decisions", "events"):
        text = await pool.fetchval(f"SELECT string_agg(t::text, ' ') FROM {table} t")  # noqa: S608
        assert secret not in text
        assert email not in text
        assert "[hidden]" in text


async def test_the_same_retry_key_pays_once(checks: Checks, pay: Pay, pool: Pool) -> None:
    request = pay(0.3)
    first = await checks.check(AGENT, request)
    again = await checks.check(AGENT, request)
    assert first == again
    assert await pool.fetchval("SELECT count(*) FROM ledger") == 1


async def test_a_retry_key_cannot_be_used_for_another_payment(checks: Checks, pay: Pay) -> None:
    await checks.check(AGENT, pay(0.3, retry_key="order-1"))
    with pytest.raises(TillkeeperError) as caught:
        await checks.check(AGENT, pay(0.4, retry_key="order-1"))
    assert caught.value.code is ErrorCode.RETRY_KEY_REUSED


async def paid_but_said_to_have_failed(checks: Checks, pay: Pay, pool: Pool) -> str:
    first = await checks.check(AGENT, pay(0.3))
    await checks.report(AGENT, first.decision_id, "payment_failed")
    await pool.execute("UPDATE ledger SET state = 'spent', spent_at = settle_by")
    return first.decision_id


async def test_nobody_pays_twice_for_a_payment_that_seemed_to_fail(
    checks: Checks, pay: Pay, pool: Pool
) -> None:
    await paid_but_said_to_have_failed(checks, pay, pool)
    again = await checks.check(AGENT, pay(0.3))
    assert again.decision is Verdict.BLOCK
    assert codes(again) == {ReasonCode.DUPLICATE_PAYMENT}
    assert again.next_step.action is NextAction.STOP


async def test_a_payment_that_really_failed_can_be_tried_again(checks: Checks, pay: Pay) -> None:
    first = await checks.check(AGENT, pay(0.3))
    await checks.report(AGENT, first.decision_id, "payment_failed")
    assert (await checks.check(AGENT, pay(0.3))).decision is Verdict.ALLOW


@pytest.mark.parametrize(
    "change",
    [
        {"amount": "300001"},
        {"payee": "0x" + "c1" * 20},
        {"resource": "https://weather.example/another"},
    ],
)
async def test_another_payment_is_not_a_repeat(
    checks: Checks, pay: Pay, pool: Pool, change: dict[str, str]
) -> None:
    await paid_but_said_to_have_failed(checks, pay, pool)
    assert (await checks.check(AGENT, pay(0.3, **change))).decision is Verdict.ALLOW


async def test_a_repeat_is_allowed_after_a_while(
    checks: Checks, pay: Pay, pool: Pool, time_passes: TimeMachine
) -> None:
    await paid_but_said_to_have_failed(checks, pay, pool)
    await time_passes(timedelta(minutes=11))
    assert (await checks.check(AGENT, pay(0.3))).decision is Verdict.ALLOW


async def test_the_last_report_counts(checks: Checks, pay: Pay, pool: Pool) -> None:
    first = await paid_but_said_to_have_failed(checks, pay, pool)
    assert not await checks.report(AGENT, first, "payment_failed"), "nothing new"
    assert await checks.report(AGENT, first, "delivered")
    assert (await checks.check(AGENT, pay(0.3))).decision is Verdict.ALLOW


async def test_an_agent_can_report_only_its_own_payments(checks: Checks, pay: Pay) -> None:
    first = await checks.check(AGENT, pay(0.3))
    with pytest.raises(TillkeeperError) as caught:
        await checks.report(HELPER, first.decision_id, "payment_failed")
    assert caught.value.code is ErrorCode.NOT_FOUND


async def test_a_held_payment_waits_for_a_person(checks: Checks, pay: Pay, pool: Pool) -> None:
    request = pay(0.8)
    held = await checks.check(AGENT, request)
    assert held.decision is Verdict.HOLD
    assert held.next_step.action is NextAction.WAIT
    assert held.approval_token is None
    assert await pool.fetchval("SELECT count(*) FROM ledger") == 0

    assert (await checks.check(AGENT, request)).decision is Verdict.HOLD
    approved = await checks.answer(PERSON, held.decision_id, approve=True)
    assert approved.decision is Verdict.ALLOW
    assert codes(approved) == {ReasonCode.APPROVED_BY_PERSON}
    assert await checks.check(AGENT, request) == approved
    assert await checks.get("acme", "research-bot", held.decision_id) == approved


async def test_an_agent_can_have_a_lower_approval_limit(
    checks: Checks, owner: OwnerActions, pay: Pay
) -> None:
    agent = "[agents.research-bot]"
    await owner.set_policy(PERSON, POLICY.replace(agent, f"{agent}\napproval_above = '0.2'"))
    assert (await checks.check(AGENT, pay(0.1))).decision is Verdict.ALLOW
    held = await checks.check(AGENT, pay(0.3))
    assert held.decision is Verdict.HOLD
    helper = pay(0.3, agent="search-helper", parent_agent="research-bot")
    assert (await checks.check(HELPER, helper)).decision is Verdict.HOLD, "its parent has the limit"


async def test_a_refused_payment_stays_refused(checks: Checks, pay: Pay) -> None:
    held = await checks.check(AGENT, pay(0.8))
    refused = await checks.answer(PERSON, held.decision_id, approve=False)
    assert refused.decision is Verdict.BLOCK
    with pytest.raises(TillkeeperError) as caught:
        await checks.answer(PERSON, held.decision_id, approve=True)
    assert caught.value.code is ErrorCode.ALREADY_ANSWERED


async def test_no_answer_means_no_payment(
    checks: Checks, pay: Pay, time_passes: TimeMachine
) -> None:
    held = await checks.check(AGENT, pay(0.8))
    await time_passes(timedelta(minutes=61))
    with pytest.raises(TillkeeperError) as caught:
        await checks.answer(PERSON, held.decision_id, approve=True)
    assert caught.value.code is ErrorCode.ALREADY_ANSWERED
    assert await checks.close_late_holds() == 1
    final = await checks.get("acme", None, held.decision_id)
    assert (final.decision, codes(final)) == (Verdict.BLOCK, {ReasonCode.NO_ANSWER})


async def test_a_yes_cannot_break_a_hard_limit(
    checks: Checks, owner: OwnerActions, pay: Pay
) -> None:
    """The world can change while a payment waits. The rules run again after the yes."""
    held = [await checks.check(AGENT, pay(0.8)) for _ in range(4)]
    answers = [await checks.answer(PERSON, h.decision_id, approve=True) for h in held]
    assert [a.decision for a in answers] == [Verdict.ALLOW] * 3 + [Verdict.BLOCK]
    assert codes(answers[3]) == {ReasonCode.OVER_BUDGET}

    late = await checks.check(HELPER, pay(0.1, agent="search-helper", note="to ada@example.com"))
    assert late.decision is Verdict.HOLD
    await owner.set_stop(PERSON, Stop(kind=StopKind.ALL), on=True)
    stopped = await checks.answer(PERSON, late.decision_id, approve=True)
    assert stopped.decision is Verdict.BLOCK
    assert codes(stopped) == {ReasonCode.ALL_STOPPED}


@pytest.mark.parametrize(
    ("stop", "reason"),
    [
        (Stop(kind=StopKind.ALL), ReasonCode.ALL_STOPPED),
        (Stop(kind=StopKind.AGENT, target="research-bot"), ReasonCode.AGENT_STOPPED),
        (Stop(kind=StopKind.PAYEE, target="0x" + "AB" * 20), ReasonCode.PAYEE_STOPPED),
    ],
)
async def test_stop_switches(
    checks: Checks, owner: OwnerActions, pay: Pay, stop: Stop, reason: ReasonCode
) -> None:
    await owner.set_stop(PERSON, stop, on=True)
    assert codes(await checks.check(AGENT, pay())) == {reason}
    helper = await checks.check(HELPER, pay(agent="search-helper"))
    assert codes(helper) == {reason}, "stopping an agent also stops the agents it started"
    await owner.set_stop(PERSON, stop, on=False)
    assert (await checks.check(AGENT, pay())).decision is Verdict.ALLOW


async def test_a_new_policy_applies_at_once(checks: Checks, owner: OwnerActions, pay: Pay) -> None:
    assert (await checks.check(AGENT, pay(0.4))).decision is Verdict.ALLOW
    text = POLICY.replace('per_payment = "1.00"', 'per_payment = "0.10"')
    assert await owner.set_policy(PERSON, text) == 2
    assert (await checks.check(AGENT, pay(0.4))).decision is Verdict.BLOCK


async def test_a_bad_policy_changes_nothing(owner: OwnerActions) -> None:
    with pytest.raises(TillkeeperError) as caught:
        await owner.set_policy(PERSON, "version = 1")
    assert caught.value.code is ErrorCode.INVALID_REQUEST
    assert (await owner.policy(PERSON))[0] == 1


async def test_the_log_cannot_be_changed(
    checks: Checks, pay: Pay, pool: Pool, tables_owner: Pool
) -> None:
    await checks.check(AGENT, pay())
    for change in ("UPDATE events SET kind = 'x'", "DELETE FROM events", "TRUNCATE events"):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await pool.execute(change)
        with pytest.raises(asyncpg.RaiseError, match="only be added to"):
            await tables_owner.execute(change)


async def test_the_service_cannot_turn_that_rule_off(pool: Pool) -> None:
    for change in (
        "ALTER TABLE events DISABLE TRIGGER events_add_only",
        "ALTER TABLE events RENAME TO old_events",
        "DROP TRIGGER events_add_only ON events",
        "DROP TABLE events",
        "CREATE TABLE mine (x int)",
        "INSERT INTO migrations VALUES ('9999_mine.sql')",
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await pool.execute(change)


async def test_the_clock_is_read_after_the_lock(pool: Pool) -> None:
    """Else two payments could each miss the other in the same window."""
    async with pool.acquire() as first, pool.acquire() as second:
        async with first.transaction():
            await budget.lock_owner(first, "acme")
            waiting = asyncio.create_task(_lock_in_a_transaction(second))
            await asyncio.sleep(0.2)
            assert not waiting.done()
            released_at = await first.fetchval("SELECT clock_timestamp()")
        assert await waiting >= released_at


async def _lock_in_a_transaction(connection: Connection) -> datetime:
    async with connection.transaction():
        return await budget.lock_owner(connection, "acme")
