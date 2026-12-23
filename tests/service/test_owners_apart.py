"""One owner can never see or change anything of another one, on any path of the API."""

from collections.abc import Callable
from typing import Any

import pytest

from tests.service.conftest import AGENT, PASSWORD, POLICY, Api
from tillkeeper.contracts import PaymentRequest, ReasonCode, Verdict
from tillkeeper.service.accounts import create_owner
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.login import AgentCaller

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]
MARK = "only-for-acme"
"""It is in everything that the first owner has."""


async def test_owners_never_reach_each_other(api: Api, pay: Pay, pool: Pool) -> None:
    http = api.http

    async def send(method: str, path: str, who: dict[str, str], body: Any = None) -> Any:
        return await http.request(method, path, json=body, headers=who)

    # The first owner has one of everything.
    policy = f"# {MARK}\n{POLICY}"
    await send("PUT", "/v1/policy", api.person, {"text": policy})
    key = (await send("POST", "/v1/keys", api.person, {"agent": MARK})).json()
    hook = await send("POST", "/v1/webhooks", api.person, {"url": f"https://a.example/{MARK}"})
    await send("POST", "/v1/stops", api.person, {"kind": "payee", "target": MARK})
    request = pay(0.8, task=MARK, note=MARK).model_dump(mode="json")
    held = (await send("POST", "/v1/checks", api.agent, request)).json()
    assert held["decision"] == "hold"
    hold_id, key_id, hook_id = held["decision_id"], key["key_id"], hook.json()["webhook_id"]
    ours = (hold_id, key_id, hook_id, MARK)

    # The second one uses the same names for its person and its agent.
    await create_owner(pool, "beta", "ada", PASSWORD, POLICY)
    login = {"owner": "beta", "name": "ada", "password": PASSWORD}
    session = (await http.post("/v1/login", json=login)).json()["session_key"]
    person = {"Authorization": f"Bearer {session}"}
    made = await send("POST", "/v1/keys", person, {"agent": "research-bot"})
    agent = {"Authorization": f"Bearer {made.json()['key']}"}

    # Reading: nothing of the first owner is in any list.
    looked = 0
    for path, methods in api.app.openapi()["paths"].items():
        if "get" not in methods or "{" in path:
            continue
        who = person if methods["get"]["tags"] == ["people"] else agent
        query = "?payee=" + request["payee"] if path == "/v1/payees" else ""
        # This owner blocks and stops nothing, so even that must not be seen.
        reply = await send("GET", path + query, who)
        assert reply.status_code in (200, 404), path
        assert not [word for word in ours if word in reply.text], path
        looked += 1
    assert looked >= 12
    assert (await send("GET", f"/v1/decisions/{hold_id}", agent)).status_code == 404

    # Changing: knowing an ID is not enough.
    tries: list[tuple[str, str, dict[str, str], Any]] = [
        ("POST", f"/v1/holds/{hold_id}/answer", person, {"approve": True}),
        ("POST", f"/v1/decisions/{hold_id}/review", person, {"fine": True}),
        ("POST", f"/v1/decisions/{hold_id}/outcome", agent, {"outcome": "delivered"}),
        ("DELETE", f"/v1/keys/{key_id}", person, None),
        ("DELETE", f"/v1/webhooks/{hook_id}", person, None),
    ]
    for method, path, who, body in tries:
        assert (await send(method, path, who, body)).status_code == 404, path
    # A stop has no ID. Removing the same one of their own changes nothing of ours.
    await send("POST", "/v1/stops/remove", person, {"kind": "payee", "target": MARK})

    # The first owner still has all of it, as it was.
    now = {
        path: (await send("GET", path, api.person)).text
        for path in ("/v1/holds", "/v1/agents", "/v1/webhooks", "/v1/stops", "/v1/policy")
    }
    assert hold_id in now["/v1/holds"]
    assert key_id in now["/v1/agents"]
    assert hook_id in now["/v1/webhooks"]
    assert MARK in now["/v1/stops"]
    assert MARK in now["/v1/policy"]
    alive = {"Authorization": f"Bearer {key['key']}"}
    assert (await send("GET", "/v1/me", alive)).json()["owner"] == "acme"


STRANGERS = [AgentCaller("", "beta", "research-bot"), AgentCaller("", "acme", "search-helper")]
SHOP, UNKNOWN = "0x" + "c1" * 20, "0x" + "c2" * 20
MEMORY = "SELECT memory FROM agent_memory WHERE owner = 'acme' AND agent = 'research-bot'"
every_stranger = pytest.mark.parametrize("stranger", STRANGERS, ids=["other owner", "other agent"])


async def pay_the_shop(checks: Checks, pay: Pay) -> None:
    """Let our agent pay one shop until it is a habit."""
    for _ in range(6):
        paid = await checks.check(AGENT, pay(0.02, payee=SHOP))
        assert paid.decision is Verdict.ALLOW
        await checks.report(AGENT, paid.decision_id, "delivered")


@every_stranger
async def test_naming_somebody_else_tells_nothing_about_them(
    model_checks: Checks, pay: Pay, pool: Pool, stranger: AgentCaller
) -> None:
    """The answer is a block, and its score is the one that the stranger gets for itself."""
    await create_owner(pool, "beta", "eve", PASSWORD, POLICY)
    await pay_the_shop(model_checks, pay)
    for payee, dollars in ((SHOP, 0.02), (SHOP, 0.3), (UNKNOWN, 0.02)):
        request = pay(dollars, payee=payee)
        honest = request.model_copy(update={"owner": stranger.owner, "agent": stranger.agent})
        claimed = await model_checks.preview(stranger, request)
        itself = await model_checks.preview(stranger, honest)
        assert claimed.decision is Verdict.BLOCK
        assert claimed.reasons[0].code is ReasonCode.IDENTITY_MISMATCH
        assert claimed.risk_score == itself.risk_score
        assert claimed.expected_loss == itself.expected_loss


@every_stranger
async def test_naming_somebody_else_changes_nothing_for_them(
    model_checks: Checks, pay: Pay, pool: Pool, stranger: AgentCaller
) -> None:
    """A complaint about a blocked payment must not land in the memory of the agent it names."""
    await create_owner(pool, "beta", "eve", PASSWORD, POLICY)
    await pay_the_shop(model_checks, pay)
    remembered = await pool.fetchval(MEMORY)
    blocked = await model_checks.check(stranger, pay(0.02, payee=SHOP))
    assert blocked.decision is Verdict.BLOCK
    await model_checks.report(stranger, blocked.decision_id, "not_delivered")
    assert await pool.fetchval(MEMORY) == remembered
