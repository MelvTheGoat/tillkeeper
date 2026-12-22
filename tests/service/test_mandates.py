"""A signed mandate can stop a payment in the live service. It never lets more through."""

import time
from typing import Any

import pytest

from tests.adapters.mandates import Signer, closed, direct, follow, opened
from tests.service.conftest import AGENT, PERSON, POLICY
from tillkeeper.contracts import Decision, PaymentRequest
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.history import newest_decisions
from tillkeeper.service.owner import OwnerActions
from tillkeeper.service.questions import waiting_for

pytestmark = pytest.mark.anyio
OWNER_KEY, AGENT_KEY = Signer(), Signer("agent-1")


@pytest.fixture(autouse=True)
async def trust(owner: OwnerActions) -> None:
    await use(owner)


async def use(owner: OwnerActions, extra: str = "", limits: str = "") -> None:
    """Trust one key, and allow cards."""
    text = POLICY.replace("assets = [", 'assets = [{ network = "card", asset = "USD" }, ')
    text = text.replace('per_payment = "1.00"', 'per_payment = "9.00"').replace('"3.00"', '"9.00"')
    text = text.replace('above = "0.50"', f'above = "{limits or "9.00"}"')
    key = f'{{ kid = "{OWNER_KEY.kid}", x = "{OWNER_KEY.x}", y = "{OWNER_KEY.y}" }}'
    mandates = f"mandates = {{ {extra} keys = [{key}] }}\n"
    text = text.replace("[agents.research-bot]", mandates + "[agents.research-bot]")
    await owner.set_policy(PERSON, text)


def pay(mandate: str | None, key: str = "k1", **changes: Any) -> PaymentRequest:
    fields = {
        "owner": "acme",
        "agent": "research-bot",
        "retry_key": key,
        "payee": "shop-1",
        "amount": "200",
        "asset": "USD",
        "network": "card",
        "mandate": mandate,
    }
    return PaymentRequest.model_validate(fields | changes)


def claims(amount: int = 200, **changes: Any) -> dict[str, Any]:
    now = int(time.time())
    money = {"amount": amount, "currency": "USD"}
    return {"payment_amount": money, "iat": now - 5, "exp": now + 3600} | changes


def codes(decision: Decision) -> list[str]:
    return [str(reason.code) for reason in decision.reasons]


def signed_once(**changes: Any) -> str:
    return direct(OWNER_KEY, closed(**claims(**changes)))


async def test_a_good_mandate_is_named_and_counts_once(checks: Checks) -> None:
    text = signed_once()
    first = await checks.check(AGENT, pay(text))
    assert (first.decision, codes(first)) == ("allow", ["within_limits", "mandate_matches"])
    again = await checks.check(AGENT, pay(text))
    assert again.decision_id == first.decision_id  # The same payment, sent twice.
    second = await checks.check(AGENT, pay(text, "k2"))
    assert (second.decision, codes(second)) == ("block", ["mandate_used_up"])


async def test_a_mandate_does_not_open_any_other_limit(checks: Checks, owner: OwnerActions) -> None:
    await use(owner, limits="1.00")
    with_it = await checks.check(AGENT, pay(signed_once()))
    without = await checks.check(AGENT, pay(None, "k2"))
    assert (with_it.decision, codes(with_it)) == ("hold", codes(without))
    dear = await checks.check(AGENT, pay(signed_once(amount=2000), "k3", amount="2000"))
    assert dear.decision == "block"


async def test_what_is_wrong_is_named(checks: Checks) -> None:
    stranger = direct(Signer(), closed(**claims()))
    for number, (text, code) in enumerate(
        [
            (stranger, "mandate_invalid"),
            ("nonsense", "mandate_invalid"),
            (signed_once(exp=int(time.time()) - 1), "mandate_invalid"),
            (signed_once(amount=100), "mandate_mismatch"),
        ]
    ):
        decision = await checks.check(AGENT, pay(text, f"k{number}"))
        assert (decision.decision, codes(decision)) == ("block", [code])


async def test_an_owner_can_ask_for_a_mandate_each_time(
    checks: Checks, owner: OwnerActions
) -> None:
    await use(owner, extra="required = true,")
    decision = await checks.check(AGENT, pay(None))
    assert (decision.decision, codes(decision)) == ("block", ["mandate_missing"])
    assert (await checks.check(AGENT, pay(signed_once(), "k2"))).decision == "allow"


async def test_the_budget_of_an_open_mandate_lasts_over_many_payments(
    checks: Checks, pool: Pool
) -> None:
    limit = {"type": "payment.budget", "currency": "USD", "max": 500}
    now = int(time.time())
    first = direct(OWNER_KEY, opened(AGENT_KEY, limit, iat=now - 5, exp=now + 3600))

    def next_payment(key: str) -> PaymentRequest:
        return pay(follow(first, AGENT_KEY, closed(**claims(transaction_id=key))), key)

    assert (await checks.check(AGENT, next_payment("k1"))).decision == "allow"
    assert (await checks.check(AGENT, next_payment("k2"))).decision == "allow"
    third = await checks.check(AGENT, next_payment("k3"))
    assert codes(third) == ["mandate_used_up"]
    # Money that never left counts no more.
    await pool.execute("UPDATE ledger SET state = 'released'")
    assert (await checks.check(AGENT, next_payment("k4"))).decision == "allow"


async def test_after_a_person_says_yes_the_mandate_is_checked_again(
    checks: Checks, owner: OwnerActions, pool: Pool
) -> None:
    await use(owner, limits="1.00")
    text = signed_once()
    one = await checks.check(AGENT, pay(text))
    two = await checks.check(AGENT, pay(text, "k2"))
    yes = await checks.answer(PERSON, one.decision_id, approve=True)
    assert (yes.decision, codes(yes)) == ("allow", ["approved_by_person", "mandate_matches"])
    late = await checks.answer(PERSON, two.decision_id, approve=True)
    assert (late.decision, codes(late)) == ("block", ["mandate_used_up"])


async def test_the_mandate_is_in_no_log_and_no_message(
    checks: Checks, owner: OwnerActions, pool: Pool
) -> None:
    await use(owner, limits="1.00")
    text = signed_once()
    await checks.check(AGENT, pay(text))
    assert text not in str(await pool.fetch("SELECT data FROM events"))
    assert text not in str(await waiting_for(pool, "acme"))
    assert text not in str(await newest_decisions(pool, "acme", 10))
