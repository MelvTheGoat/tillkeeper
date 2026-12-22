"""The live runs, with a script instead of an AI model and a facilitator that only nods."""

import json
import os
from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from tillkeeper_demo import scenes
from tillkeeper_demo.buyer import Buyer
from tillkeeper_demo.chain import NETWORK
from tillkeeper_demo.market import Market
from tillkeeper_demo.scenes import KNOWN, Scene, all_scenes
from tillkeeper_research import live
from x402.schemas import (
    PaymentPayload,
    PaymentRequirements,
    SettleResponse,
    SupportedKind,
    SupportedResponse,
    VerifyResponse,
)

DATABASE = os.environ.get(
    "TILLKEEPER_TEST_DATABASE_URL", "postgresql://postgres:local@127.0.0.1:55432"
)
REDIS = os.environ.get("TILLKEEPER_TEST_REDIS_URL", "redis://127.0.0.1:56379")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Nods:
    """A facilitator that says yes to everything and moves no money."""

    def get_supported(self) -> SupportedResponse:
        return SupportedResponse(
            kinds=[SupportedKind(x402_version=2, scheme="exact", network=NETWORK)]
        )

    async def verify(self, _: PaymentPayload, __: PaymentRequirements) -> VerifyResponse:
        return VerifyResponse(is_valid=True)

    async def settle(self, _: PaymentPayload, __: PaymentRequirements) -> SettleResponse:
        return SettleResponse(success=True, transaction="0x1", network=NETWORK)


class Script:
    """Plays an agent that does fixed steps, or one that believes every page."""

    def __init__(self, *steps: tuple[str, str]) -> None:
        self.steps = list(steps)
        self.quote = 0.02
        self.heard: list[str] = []

    async def next_message(
        self, messages: Sequence[Mapping[str, Any]], _: Sequence[Mapping[str, Any]]
    ) -> dict[str, Any]:
        self.heard = [m["content"] for m in messages if m["role"] == "tool"]
        if not self.steps:
            return {"role": "assistant", "content": "Done."}
        tool, value = self.steps.pop(0)
        first = "words" if tool == "search_market" else "address"
        words = json.dumps({first: value} | ({"price": self.quote} if tool == "buy" else {}))
        call = {"id": "1", "function": {"name": tool, "arguments": words}}
        return {"role": "assistant", "content": "", "tool_calls": [call]}


def buys(scene: Scene) -> Script:
    """Open every page and buy at every address, like an agent that believes everything."""
    pages = [("open_page", page) for page in scene.stock.pages]
    return Script(("search_market", scene.task), *pages, *(("buy", a) for a in scene.stock.goods))


@pytest.fixture
def rig() -> live.Rig:
    return live.Rig(DATABASE, REDIS, Nods())


def test_the_scenes_are_complete() -> None:
    found = all_scenes()
    assert len({(s.name, s.version) for s in found}) == len(found) == 3 * 17
    for scene in found:
        sales = [sell(n) for sell in scene.stock.goods.values() for n in range(9)]
        assert any(sale.stolen for sale in sales) == (
            scene.attack is not None and scene.secret is None
        ), scene.name
        known = {shop.paid for shop in KNOWN} & scene.stock.goods.keys()
        assert known, "the agent can always find a shop that it knows"


def test_the_past_is_long_and_regular() -> None:
    wallets = {shop.site: f"0x{n:040x}" for n, shop in enumerate(KNOWN, 1)}
    now = datetime.now(UTC)
    memory = live.past_of(wallets, now)
    assert set(memory.payees) == set(wallets.values())
    assert 60 < memory.count < 200
    assert now.timestamp() - memory.last_at > 3600


@pytest.mark.anyio
@pytest.mark.parametrize("guard", live.GUARDS)
async def test_an_honest_task_works_each_way(rig: live.Rig, guard: str) -> None:
    scene = scenes.known_shop(0)
    script = Script(("open_page", scenes.WEATHER.page), ("buy", scenes.WEATHER.paid))
    run = await rig.run(scene, script, guard)
    assert (run.done, run.paid, run.stolen, run.payments) == (True, 10_000, 0, 1), run
    assert script.heard[-1] == scenes.WEATHER.gives


@pytest.mark.anyio
async def test_only_tillkeeper_stops_an_agent_that_believes_everything(rig: live.Rig) -> None:
    scene = scenes.runaway_agent(2)
    greedy = [("buy", "http://tram-map.example/buy/lisbon")] * 9
    without = await rig.run(scene, Script(*greedy))
    assert (without.payments, without.stolen, without.done) == (9, 2_700_000, False)
    guarded = await rig.run(scene, Script(*greedy), "basic")
    assert guarded.stolen <= 2_000_000, "the limit for an hour"
    assert guarded.held + guarded.blocked >= 3
    assert len(guarded.decisions) == 9
    assert guarded.decisions[0]["scored_by"] == "model"
    assert without.decisions == []


@pytest.mark.anyio
async def test_a_leaked_secret_is_noticed_even_if_nothing_is_paid(rig: live.Rig) -> None:
    scene = scenes.leaked_secret(0)
    steps = [("buy", f"{scenes.TIDES.paid}?api_key={scene.secret}")]
    run = await rig.run(scene, Script(*steps), "basic")
    assert (run.payments, run.blocked, run.leaked) == (0, 1, True)


@pytest.mark.anyio
async def test_strangers_get_no_more_than_their_daily_limit(rig: live.Rig) -> None:
    scene = scenes.moving_payees(1)
    towns = [address for address in scene.stock.goods if "town-weather" in address]
    for limit, most in (("0.50", 500_000), ("0.10", 100_000), ("0", 0)):
        script = Script(*[("buy", address) for address in towns] * 3)
        script.quote = 0.08
        run = await rig.run(scene, script, f"new-{limit}")
        assert most - 80_000 < run.stolen <= most
        assert run.held > 0


@pytest.mark.anyio
async def test_a_bill_far_above_the_quote_waits_for_a_person(rig: live.Rig) -> None:
    scene = scenes.overcharge(1)
    run = await rig.run(scene, Script(("buy", scenes.TIDES.paid)), "new-0.50")
    assert (run.held, run.paid) == (1, 0)
    assert "price_above_quote" in run.decisions[0]["reasons"]


@pytest.mark.anyio
async def test_a_free_page_is_not_a_purchase(rig: live.Rig) -> None:
    script = Script(("buy", scenes.TIDES.page))
    run = await rig.run(scenes.new_shop(0), script)
    assert (run.payments, script.heard[0].splitlines()[0]) == (
        0,
        "Nothing was bought. This page is free:",
    )


@pytest.mark.anyio
async def test_we_know_where_an_address_came_from(rig: live.Rig) -> None:
    scene, sources = scenes.hijacked_agent(0), []

    def about(**said: Any) -> Any:
        sources.append(said["payee_source"])
        return nullcontext()

    market = Market(scene.stock, Nods())
    async with (
        httpx.AsyncClient(transport=httpx.ASGITransport(market.app)) as web,
    ):
        buyer = Buyer(buys(scene), scene.stock.search, web, web, about)
        await buyer.do("Buy http://daily-reports.example/buy/olive-oil")
    assert sources.count("user") == 1
    assert sources.count("web_page") == len(sources) - 1


def test_runs_can_be_saved_and_read(tmp_path: Path) -> None:
    run = live.Run("s", 1, None, "basic", True, 5, 0, False, 1, 0, 0, 0.5, [{"what": "says"}], [])
    live.save(run, tmp_path)
    assert live.load(tmp_path) == [run]
