"""The gateway pays for one agent, at known sellers only, and never for a web page."""

from collections.abc import AsyncIterator

import httpx
import pytest
from tillkeeper_client.gateway import from_environment, make_app

from clients.python.tests.conftest import World

pytestmark = pytest.mark.anyio


@pytest.fixture
async def agent(world: World) -> AsyncIterator[httpx.AsyncClient]:
    """Return a plain HTTP client that talks to the gateway."""
    sellers = {"shop": "https://shop.example/api"}
    app = make_app(world.keeper(), sellers, transport=httpx.MockTransport(world.shop))
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://localhost") as http,
    ):
        yield http


async def test_it_pays_and_passes_the_goods_on(world: World, agent: httpx.AsyncClient) -> None:
    headers = {
        "Tillkeeper-Task": "Buy a report",
        "Tillkeeper-Quote": "9000",
        "X-Extra": "1",
        "Payment-Signature": "mine",
    }
    reply = await agent.post("/shop/a%2Fb/c?day=1", content=b"body", headers=headers)
    assert reply.json() == {"content": "the goods"}
    unpaid, paid = world.shop_requests
    assert str(paid.url) == "https://shop.example/api/a%2Fb/c?day=1"
    assert paid.content == b"body"
    assert (paid.headers["x-extra"], paid.headers["host"]) == ("1", "shop.example")
    assert "payment-signature" not in unpaid.headers, "only the gateway makes payments"
    ours = [name for sent in (unpaid, paid) for name in sent.headers if "tillkeeper" in name]
    assert not ours, "the seller must not learn the task or the expected price"
    assert (world.checks[0]["task"], world.checks[0]["quoted_amount"]) == ("Buy a report", "9000")


async def test_a_quote_must_be_a_number(world: World, agent: httpx.AsyncClient) -> None:
    for quote in (b"$0.05", b"-5", "\u0663".encode()):
        reply = await agent.get("/shop/report", headers={b"Tillkeeper-Quote": quote})
        assert reply.status_code == 400
        assert "whole number" in reply.text
    assert not world.shop_requests


async def test_cookies_go_through_and_are_not_kept(world: World, agent: httpx.AsyncClient) -> None:
    world.shop_headers = [("Set-Cookie", "a=1; Path=/"), ("Set-Cookie", "b=2; Path=/")]
    reply = await agent.get("/shop/report")
    assert reply.headers.get_list("set-cookie") == ["a=1; Path=/", "b=2; Path=/"]
    agent.cookies.clear()
    await agent.get("/shop/report")
    assert "cookie" not in world.shop_requests[-1].headers
    await agent.get("/shop/report", headers={"Cookie": "a=1"})
    assert world.shop_requests[-1].headers["cookie"] == "a=1"


async def test_the_sellers_own_address_gets_no_extra_slash(
    world: World, agent: httpx.AsyncClient
) -> None:
    await agent.get("/shop")
    assert str(world.shop_requests[0].url) == "https://shop.example/api"


@pytest.mark.parametrize(("answer", "wait"), [("block", None), ("hold", "15")])
async def test_a_stopped_payment_is_explained(
    world: World, agent: httpx.AsyncClient, answer: str, wait: str | None
) -> None:
    world.answers = [answer]
    reply = await agent.get("/shop/report")
    assert reply.status_code == 403
    assert reply.headers.get("retry-after") == wait
    assert reply.json()["paid"] is False
    assert reply.json()["decision"]["decision"] == answer
    assert "approval_token" not in reply.text


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/other/report", 404),
        ("/shop/../admin", 404),
        ("/shop/%2e%2e/admin", 400),
        ("/shop/a/%2E%2E/%2e%2e/admin", 400),
    ],
)
async def test_only_known_sellers_and_their_own_paths(
    world: World, agent: httpx.AsyncClient, path: str, status: int
) -> None:
    assert (await agent.get(path)).status_code == status
    assert not world.shop_requests


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Host": "evil.example"},
        {"Host": "evil.example:8402"},
    ],
)
async def test_a_web_page_cannot_spend_the_money(
    world: World, agent: httpx.AsyncClient, headers: dict[str, str]
) -> None:
    assert (await agent.get("/shop/report", headers=headers)).status_code == 403
    assert not world.shop_requests


async def test_a_seller_without_a_fitting_offer(world: World, agent: httpx.AsyncClient) -> None:
    world.offers = [world.offer(scheme="upto")]
    reply = await agent.get("/shop/report")
    assert reply.status_code == 502
    assert "no offer" in reply.json()["message"]


async def test_an_open_stream_is_refused(world: World, agent: httpx.AsyncClient) -> None:
    reply = await agent.get("/shop/mcp", headers={"Accept": "text/event-stream"})
    assert reply.status_code == 405
    assert not world.shop_requests


async def test_if_tillkeeper_is_down_nothing_is_paid(
    world: World, agent: httpx.AsyncClient
) -> None:
    world.core_is_down = True
    reply = await agent.get("/shop/report")
    assert reply.status_code == 502
    assert reply.json()["paid"] is False
    assert not world.signed


def test_missing_settings_are_named() -> None:
    with pytest.raises(SystemExit, match="TILLKEEPER_KEY"):
        from_environment({"TILLKEEPER_URL": "http://core"})
