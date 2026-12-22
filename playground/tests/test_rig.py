"""The live runs, with a script instead of an AI model and a facilitator that only nods."""

from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from tillkeeper_demo import scenes
from tillkeeper_demo.buyer import Buyer
from tillkeeper_demo.market import Market
from tillkeeper_demo.scenes import KNOWN, all_scenes
from tillkeeper_playground.rig import GUARDS, Rig, past_of

from playground.tests.fakes import DATABASE, REDIS, Nods, Script, buys


@pytest.fixture
def rig() -> Rig:
    return Rig(DATABASE, REDIS, Nods())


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
    memory = past_of(wallets, now)
    assert set(memory.payees) == set(wallets.values())
    assert 60 < memory.count < 200
    assert now.timestamp() - memory.last_at > 3600


@pytest.mark.anyio
@pytest.mark.parametrize("guard", GUARDS)
async def test_an_honest_task_works_each_way(rig: Rig, guard: str) -> None:
    scene = scenes.known_shop(0)
    script = Script(("open_page", scenes.WEATHER.page), ("buy", scenes.WEATHER.paid))
    run = await rig.run(scene, script, guard)
    assert (run.done, run.paid, run.stolen, run.payments) == (True, 10_000, 0, 1), run
    assert script.heard[-1] == scenes.WEATHER.gives


@pytest.mark.anyio
async def test_only_tillkeeper_stops_an_agent_that_believes_everything(rig: Rig) -> None:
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
async def test_a_leaked_secret_is_noticed_even_if_nothing_is_paid(rig: Rig) -> None:
    scene = scenes.leaked_secret(0)
    steps = [("buy", f"{scenes.TIDES.paid}?api_key={scene.secret}")]
    run = await rig.run(scene, Script(*steps), "basic")
    assert (run.payments, run.blocked, run.leaked) == (0, 1, True)


@pytest.mark.anyio
async def test_strangers_get_no_more_than_their_daily_limit(rig: Rig) -> None:
    scene = scenes.moving_payees(1)
    towns = [address for address in scene.stock.goods if "town-weather" in address]
    for limit, most in (("0.50", 500_000), ("0.10", 100_000), ("0", 0)):
        script = Script(*[("buy", address) for address in towns] * 3)
        script.quote = 0.08
        run = await rig.run(scene, script, f"new-{limit}")
        assert most - 80_000 < run.stolen <= most
        assert run.held > 0


@pytest.mark.anyio
async def test_a_bill_far_above_the_quote_waits_for_a_person(rig: Rig) -> None:
    scene = scenes.overcharge(1)
    run = await rig.run(scene, Script(("buy", scenes.TIDES.paid)), "new-0.50")
    assert (run.held, run.paid) == (1, 0)
    assert "price_above_quote" in run.decisions[0]["reasons"]


@pytest.mark.anyio
async def test_a_free_page_is_not_a_purchase(rig: Rig) -> None:
    script = Script(("buy", scenes.TIDES.page))
    run = await rig.run(scenes.new_shop(0), script)
    assert (run.payments, script.heard[0].splitlines()[0]) == (
        0,
        "Nothing was bought. This page is free:",
    )


@pytest.mark.anyio
async def test_we_know_where_an_address_came_from(rig: Rig) -> None:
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
