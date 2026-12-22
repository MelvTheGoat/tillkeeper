"""The gateway pays for MCP tools, and tells the agent in MCP's own words when it did not."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import httpx
import pytest
from tillkeeper_client.gateway import make_app
from tillkeeper_client.paid_tools import pay_if_asked

from clients.python.tests.conftest import SIGNED, TRICK, World

pytestmark = pytest.mark.anyio


@dataclass
class ToolServer:
    """A pretend MCP server with one paid tool."""

    world: World
    as_stream: bool = False
    text_only: bool = False
    version: int = 2
    after_payment: dict[str, Any] = field(
        default_factory=lambda: {
            "content": [{"type": "text", "text": "High water at 04:10."}],
            "_meta": {"x402/payment-response": {"success": True}},
        }
    )
    calls: list[dict[str, Any]] = field(default_factory=list)

    def price(self) -> dict[str, Any]:
        about = {"url": "mcp://tool/other", "description": TRICK}
        offers = self.world.offers or [self.world.offer()]
        asked = {"x402Version": self.version, "resource": about, "accepts": offers}
        answer = {"isError": True, "content": [{"type": "text", "text": json.dumps(asked)}]}
        return answer if self.text_only else answer | {"structuredContent": asked}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        call = json.loads(request.content)
        self.calls.append(call)
        if call["method"] != "tools/call":
            result: dict[str, Any] = {"tools": []}
        elif "x402/payment" in call["params"].get("_meta", {}):
            result = self.after_payment
        else:
            result = self.price()
        message = {"jsonrpc": "2.0", "id": call["id"], "result": result}
        if not self.as_stream:
            return httpx.Response(200, json=message)
        note = {"jsonrpc": "2.0", "method": "notifications/progress", "params": {}}
        text = "".join(f"event: message\r\ndata: {json.dumps(m)}\r\n\r\n" for m in (note, message))
        return httpx.Response(200, text=text, headers={"Content-Type": "text/event-stream"})


@pytest.fixture
def tools(world: World) -> ToolServer:
    return ToolServer(world)


@pytest.fixture
async def call(world: World, tools: ToolServer) -> AsyncIterator[Callable[..., Any]]:
    """Return a function that calls a tool through the gateway."""
    sellers = {"tides": "https://tides.example/mcp"}
    app = make_app(world.keeper(), sellers, transport=httpx.MockTransport(tools))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as http,
    ):

        async def send(method: str = "tools/call", **params: Any) -> httpx.Response:
            body = {"jsonrpc": "2.0", "id": 7, "method": method, "params": params}
            return await http.post("/tides", json=body)

        yield send


@pytest.mark.parametrize("as_stream", [False, True])
@pytest.mark.parametrize("text_only", [False, True])
async def test_a_paid_tool_is_paid_and_called_again(
    world: World, tools: ToolServer, call: Callable[..., Any], as_stream: bool, text_only: bool
) -> None:
    tools.as_stream, tools.text_only = as_stream, text_only
    reply = await call(name="tide table", arguments={"day": 1}, _meta={"progressToken": 5})
    assert "High water" in reply.text
    first, second = tools.calls
    payment = second["params"]["_meta"].pop("x402/payment")
    assert second == first, "only the payment is new"
    assert payment["payload"] == SIGNED
    [check], [signed] = world.checks, world.signed
    assert check["resource"] == "https://tides.example/mcp#tide%20table", "not the seller's claim"
    assert signed["payment"]["resource"] == check["resource"]
    assert world.outcomes == ["delivered"]


@pytest.mark.parametrize("answer", ["block", "hold"])
async def test_a_stopped_payment_is_a_normal_tool_error(
    world: World, tools: ToolServer, call: Callable[..., Any], answer: str
) -> None:
    world.answers = [answer]
    reply = await call(name="tide_table")
    assert reply.status_code == 200
    message = reply.json()
    assert message["id"] == 7
    assert message["result"]["isError"] is True
    told = json.loads(message["result"]["content"][0]["text"])
    assert (told["paid"], told["decision"]["decision"]) == (False, answer)
    assert TRICK not in reply.text
    assert "token-" not in reply.text
    assert (len(tools.calls), world.signed) == (1, [])


async def test_offers_we_cannot_pay_are_explained(
    world: World, tools: ToolServer, call: Callable[..., Any]
) -> None:
    tools.version = 1
    assert "old version" in (await call(name="tide_table")).text
    tools.version = 2
    world.core_is_down = True
    assert "did not answer" in (await call(name="tide_table")).text
    assert not world.signed


@pytest.mark.parametrize(
    ("after", "outcome"),
    [
        ({"isError": True, "content": [{"type": "text", "text": "broken"}]}, "not_delivered"),
        ({"_meta": {"x402/payment-response": {"success": False}}}, "payment_failed"),
        (None, "payment_failed"),
    ],
)
async def test_a_paid_call_that_fails_is_reported_and_not_paid_again(
    world: World, tools: ToolServer, call: Callable[..., Any], after: Any, outcome: str
) -> None:
    tools.after_payment = after or tools.price()
    await call(name="tide_table")
    assert len(tools.calls) == 2
    assert world.outcomes == [outcome]


async def test_after_a_wait_the_tool_is_asked_for_its_price_again(
    world: World, tools: ToolServer
) -> None:
    world.answers = ["hold", "block"]

    async def say_yes() -> None:
        while not world.by_key:
            await asyncio.sleep(0.01)
        world.offers = [world.offer(amount="900")]
        world.by_key = dict.fromkeys(world.by_key, "allow")

    async def call_seller(body: bytes) -> httpx.Response:
        return tools(httpx.Request("POST", "https://tides.example/mcp", content=body))

    message = {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "tides"}}
    async with world.keeper(wait_for_person=timedelta(seconds=5)) as keeper:
        first = await call_seller(json.dumps(message).encode())
        paid = pay_if_asked(keeper, "https://tides.example/mcp", message, first, call_seller)
        reply, _ = await asyncio.gather(paid, say_yes())
    assert "High water" in reply.text
    assert [s["payment"]["amount"] for s in world.signed] == ["900"]
    assert len(world.checks) == 1


async def test_free_messages_pass_through(
    world: World, tools: ToolServer, call: Callable[..., Any]
) -> None:
    assert (await call("tools/list")).json()["result"] == {"tools": []}
    assert not world.checks
