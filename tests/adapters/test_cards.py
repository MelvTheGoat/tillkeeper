"""The card company asks, and gets a yes only if Tillkeeper says so in time."""

import asyncio
import hashlib
import hmac
import json
import time
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from tillkeeper import card_gateway
from tillkeeper.adapters.cards import NotSigned, check_signature
from tillkeeper.card_gateway import CardGateway, make_app
from tillkeeper.remote import Remote

pytestmark = pytest.mark.anyio
SECRET = "whsec_only_for_tests"  # noqa: S105 - made up


def event(**changes: Any) -> dict[str, Any]:
    """Write the message about a shop that wants 4 dollars."""
    asked = {
        "id": "iauth_1",
        "object": "issuing.authorization",
        "amount": 0,
        "livemode": False,
        "card": {"id": "ic_buyer"},
        "merchant_data": {"name": "PAPER SHOP", "network_id": "1234567890"},
        "pending_request": {"amount": 400, "currency": "usd"},
    }
    return {
        "id": changes.pop("event_id", "evt_1"),
        "type": changes.pop("type", "issuing_authorization.request"),
        "livemode": changes.pop("event_livemode", False),
        "data": {"object": asked | changes},
    }


def sign(body: bytes, at: float | None = None, secret: str = SECRET) -> str:
    moment = int(time.time() if at is None else at)
    found = hmac.new(secret.encode(), f"{moment}.".encode() + body, hashlib.sha256)
    return f"t={moment},v0=ignored,v1={found.hexdigest()}"


class Service:
    """Stands in for the Tillkeeper API."""

    def __init__(self) -> None:
        self.verdict, self.slow = "allow", 0.0
        self.checks: list[dict[str, Any]] = []
        self.later: dict[str, str] = {}

    def _decision(self, name: str, verdict: str) -> dict[str, Any]:
        now = datetime.now(UTC)
        token = {"approval_token": "t", "token_expires_at": str(now + timedelta(minutes=5))}
        step = {"allow": "pay", "hold": "wait", "block": "stop"}[verdict]
        again = {"check_again_at": str(now)} if verdict == "hold" else {}
        return {
            "decision_id": name,
            "decision": verdict,
            "currency": "USD",
            "amount_shown": "4.00 USD",
            "reasons": [{"code": "within_limits", "text": "Fine."}],
            "next_step": {"action": step, **again},
            "scored_by": "rules",
            "decided_at": str(now),
            **(token if verdict == "allow" else {}),
        }

    async def answer(self, request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(self.slow)
        if request.url.path == "/v1/me":
            return httpx.Response(200, json={"owner": "acme", "agent": "buyer"})
        if request.method == "GET":
            name = request.url.path.rpartition("/")[2]
            return httpx.Response(200, json=self._decision(name, self.later[name]))
        self.checks.append(json.loads(request.content))
        name = f"dec_{len(self.checks):024x}"
        self.later[name] = self.verdict
        return httpx.Response(200, json=self._decision(name, self.verdict))


@pytest.fixture
def service() -> Service:
    return Service()


@pytest.fixture
async def shop(service: Service) -> AsyncIterator[httpx.AsyncClient]:
    remote = Remote("http://keeper.test", "key", httpx.MockTransport(service.answer))
    app = make_app(CardGateway({"ic_buyer": remote}, SECRET))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://cards.test") as client:
        yield client
    await remote.__aexit__()


async def send(shop: httpx.AsyncClient, data: Any, sign: Callable[..., str] = sign) -> Any:
    body = json.dumps(data).encode()
    reply = await shop.post("/cards", content=body, headers={"Stripe-Signature": sign(body)})
    return reply.json() if reply.is_success else reply.status_code


async def test_a_yes_and_a_no(shop: httpx.AsyncClient, service: Service) -> None:
    yes = await send(shop, event())
    assert yes["approved"] is True
    assert yes["metadata"]["tillkeeper_decision"].startswith("dec_")
    asked = service.checks[0]
    assert (asked["payee"], asked["amount"], asked["asset"]) == ("1234567890", "400", "USD")
    assert (asked["network"], asked["payee_name"]) == ("card", "PAPER SHOP")
    service.verdict = "block"
    assert (await send(shop, event(event_id="evt_2")))["approved"] is False


async def test_more_money_later_is_checked_again(shop: httpx.AsyncClient, service: Service) -> None:
    await send(shop, event())
    await send(shop, event(event_id="evt_2", amount=400, approved=True))
    assert [c["retry_key"] for c in service.checks] == ["evt_1", "evt_2"]


async def test_after_a_yes_of_a_person_the_next_try_goes_through_once(
    shop: httpx.AsyncClient, service: Service
) -> None:
    service.verdict = "hold"
    assert (await send(shop, event()))["approved"] is False
    assert (await send(shop, event(event_id="evt_2")))["approved"] is False
    assert len(service.checks) == 1  # The person is asked once.
    service.later = dict.fromkeys(service.later, "allow")
    other = event(event_id="evt_3", pending_request={"amount": 401, "currency": "usd"})
    assert (await send(shop, other))["approved"] is False
    assert (await send(shop, event(event_id="evt_4")))["approved"] is True
    assert (await send(shop, event(event_id="evt_5")))["approved"] is False


async def test_no_answer_in_time_means_no(
    shop: httpx.AsyncClient, service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(card_gateway, "ANSWER_WITHIN", 0.01)
    service.slow = 1
    answer = await send(shop, event())
    assert answer == {"approved": False, "metadata": {"tillkeeper": "no_answer"}}


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"livemode": True}, "real_money"),
        ({"event_livemode": True}, "real_money"),
        ({"livemode": None}, "real_money"),
        ({"card": {"id": "ic_other"}}, "unknown_card"),
        ({"card": None}, "cannot_read"),
        ({"pending_request": None}, "cannot_read"),
        ({"pending_request": {"amount": "400", "currency": "usd"}}, "cannot_read"),
        ({"pending_request": {"amount": -4, "currency": "usd"}}, "cannot_read"),
        ({"merchant_data": {}}, "cannot_read"),
    ],
)
async def test_what_is_always_declined(
    shop: httpx.AsyncClient, service: Service, changes: dict[str, Any], why: str
) -> None:
    answer = await send(shop, event(**changes))
    assert answer == {"approved": False, "metadata": {"tillkeeper": why}}
    assert not service.checks


async def test_asking_if_a_card_is_valid_moves_no_money(
    shop: httpx.AsyncClient, service: Service
) -> None:
    answer = await send(shop, event(pending_request={"amount": 0, "currency": "usd"}))
    assert answer["approved"] is True
    assert not service.checks


async def test_other_messages_need_no_answer(shop: httpx.AsyncClient) -> None:
    assert await send(shop, event(type="issuing_authorization.created")) == {"received": True}


async def test_only_the_card_company_is_heard(shop: httpx.AsyncClient, service: Service) -> None:
    for bad in (
        lambda body: "",
        lambda body: sign(body, secret="other"),  # noqa: S106 - made up
        lambda body: sign(body + b" "),
        lambda body: sign(body, at=time.time() - 301),
        lambda body: sign(body, at=time.time() + 301),
        lambda body: sign(body).replace("v1=", "v0="),
        lambda body: "t=1," + sign(body),
    ):
        assert await send(shop, event(), bad) == 400
    assert not service.checks
    assert (await shop.post("/cards", content=b"x" * 200_001)).status_code == 413


def test_a_signature_from_outside_this_repo() -> None:
    """Made with another tool: `printf '1798765432.{}' | openssl dgst -sha256 -hmac whsec_test`."""
    seal = "be292db3215c89b6b43abdf38e5f783899eecb6adede0cc5bb787e548a967895"
    check_signature(b"{}", f"t=1798765432,v1={seal}", "whsec_test", 1798765432)
    with pytest.raises(NotSigned):
        check_signature(b"{ }", f"t=1798765432,v1={seal}", "whsec_test", 1798765432)
