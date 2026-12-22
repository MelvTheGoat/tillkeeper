"""The reader and the lists of sellers, on made-up data."""

import json
from typing import Any

import httpx
import pytest
from tillkeeper_research import chain, sellers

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
