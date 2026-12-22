"""The reader, the cleaning steps and the history, on made-up payments."""

import json
from typing import Any

import httpx
import polars as pl
import pytest
from tillkeeper_research import chain, clean, history, numbers, sellers

pytestmark = pytest.mark.anyio


def topic(wallet: str) -> str:
    return "0x" + "0" * 24 + wallet[2:]


def address(number: int) -> str:
    return f"0x{number:040x}"


def line(kind: str, transaction: str, index: int, *wallets: str, units: int = 0) -> dict[str, Any]:
    return {
        "topics": [kind, *map(topic, wallets)],
        "transactionHash": transaction,
        "logIndex": hex(index),
        "blockNumber": "0x10",
        "blockTimestamp": hex(1_700_000_000),
        "data": hex(units),
    }


def table(*rows: tuple[int, int, int] | tuple[int, int, int, int]) -> pl.DataFrame:
    """Make payments from (payer, payee, units) or (payer, payee, units, time)."""
    return pl.DataFrame(
        [
            {
                "block": n,
                "time": row[3] if len(row) == 4 else n,
                "transaction": f"0x{n}",
                "payer": address(row[0]),
                "payee": address(row[1]),
                "units": row[2],
            }
            for n, row in enumerate(rows)
        ],
        schema=chain.COLUMNS,
    )


def test_a_signature_is_matched_to_the_transfer_right_after_it() -> None:
    a, b, c = address(1), address(2), address(3)
    used = [
        line(chain.AUTHORIZATION_USED, "0xaa", 4, a, b),
        line(chain.AUTHORIZATION_USED, "0xaa", 9, a, b),
        line(chain.AUTHORIZATION_USED, "0xbb", 1, a, b),
    ]
    transfers = [
        line(chain.TRANSFER, "0xaa", 2, a, c, units=7),
        line(chain.TRANSFER, "0xaa", 5, a, b, units=12500),
        line(chain.TRANSFER, "0xbb", 2, c, b, units=9),
    ]
    payments, missing = chain.join_logs(used, transfers)
    assert payments.select("payer", "payee", "units").rows() == [(a, b, 12500)]
    assert missing == 2


async def test_a_busy_node_is_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []

    async def no_wait(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("asyncio.sleep", no_wait)
    replies = iter([{"error": {"code": 15}}, {"error": {"code": 15}}, {"result": "0x2a"}])
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=next(replies)))
    async with httpx.AsyncClient(transport=transport) as http:
        assert await chain.Node(http, "https://node.example").newest_block() == 42
    assert waits == [0.5, 1.0]


async def test_a_node_that_never_answers_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chain, "TRIES", 1)
    transport = httpx.MockTransport(lambda _: httpx.Response(502, text="down"))
    async with httpx.AsyncClient(transport=transport) as http:
        with pytest.raises(chain.NodeError):
            await chain.Node(http, "https://node.example").newest_block()


@pytest.mark.parametrize("per_second", [0.5, 1, 5, 50])
@pytest.mark.parametrize("second", [0, 1, 20, 999, 1998])
async def test_the_first_block_of_a_time_is_found_at_any_speed(
    per_second: float, second: int
) -> None:
    def time_of(block: int) -> int:
        return int(block / per_second)

    def answer(request: httpx.Request) -> httpx.Response:
        block = int(json.loads(request.content)["params"][0], 16)
        return httpx.Response(200, json={"result": {"timestamp": hex(time_of(block))}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        node = chain.Node(http, "https://node.example")
        found = await chain.find_block(node, second, int(2000 * per_second))
    assert time_of(found) >= second
    assert found == 0 or time_of(found - 1) < second


def test_a_list_keeps_only_addresses_and_prices() -> None:
    usdc = chain.CHAINS["base"].usdc
    items: list[dict[str, Any]] = [
        {
            "resource": "https://seller.example/secret-name",
            "accepts": [
                {"network": "eip155:8453", "asset": usdc.upper(), "payTo": "0xAB", "amount": "5"},
                {"network": "base", "asset": usdc, "payTo": "0xcd", "maxAmountRequired": "7"},
                {"network": "base", "asset": usdc, "payTo": "0xef", "amount": "a lot"},
                {"network": "base", "asset": "0xother", "payTo": "0x1", "amount": "5"},
                {"network": "solana:1", "asset": usdc, "payTo": "0x2", "amount": "5"},
            ],
        },
        {"resource": "https://empty.example", "accepts": None},
    ]
    offers = sellers.read_offers(items, "test")
    assert offers["payee"].to_list() == ["0xab", "0xcd", "0xef"]
    assert offers["listed_units"].to_list() == [5, 7, None]
    assert "seller.example" not in offers.write_json()


def test_the_cleaning_steps() -> None:
    honest, fed, small, unlisted = 100, 101, 102, 103
    rows = [(buyer, honest, 1000) for buyer in range(1, 13)]
    rows += [(1, fed, 1_000_000), *((buyer, fed, 10) for buyer in range(2, 14))]
    rows += [(buyer, small, 1000) for buyer in range(1, 10)]
    rows += [(buyer, unlisted, 1000) for buyer in range(1, 13)]
    rows += [(honest, honest, 500)]
    listed = pl.Series([address(n) for n in (honest, fed, small)])
    sizes = [len(step.payments) for step in clean.steps(table(*rows), listed)]
    assert sizes == [47, 35, 34, 25, 12]
    last = list(clean.steps(table(*rows), listed))[-1].payments
    assert clean.totals(last) == {
        "payments": 12,
        "usdc": 0.01,
        "median_usdc": 0.001,
        "payers": 12,
        "sellers": 1,
    }


def test_totals_over_a_few_sellers_are_hidden() -> None:
    found: dict[str, float | int | None] = {"payments": 3330, "sellers": 9}
    assert clean.shown(found) == {"payments": None, "sellers": None}
    assert clean.shown(found | {"sellers": 10}) == {"payments": 3330, "sellers": 10}


def test_totals_of_nothing() -> None:
    assert clean.totals(table())["median_usdc"] is None


def test_the_history_of_a_payee() -> None:
    day = 86400
    rows = [(1, 9, 100, 0), (1, 9, 100, day), (2, 9, 300, 3 * day), (3, 8, 5, 0)]
    row = history.by_payee(table(*rows)).filter(pl.col("payee") == address(9)).to_dicts()[0]
    assert row["payers"] == 2
    assert row["repeat_payers"] == 0.5
    assert row["days_seen"] == 3
    assert row["age_days"] == 3
    assert row["prices"] == 2
    assert row["main_price_share"] == pytest.approx(2 / 3)
    assert history.gaps(table(*rows)).to_list() == [day]


def test_a_spread_over_a_few_wallets_is_not_shown() -> None:
    assert history.spread(pl.Series([1.0] * 9)) is None
    assert history.spread(pl.Series(range(101))) == {
        "p5": 5,
        "p25": 25,
        "p50": 50,
        "p75": 75,
        "p95": 95,
    }


def test_a_share_has_a_range() -> None:
    # Checked against the usual example for Wilson's method: 0 of 10 gives 0 to 0.278.
    assert numbers.share(0, 10) == {"share": 0, "low": 0, "high": 0.2775, "of": 10}
    assert numbers.share(5, 10) == {"share": 0.5, "low": 0.2366, "high": 0.7634, "of": 10}
    assert numbers.share(0, 0) == {"of": 0}
