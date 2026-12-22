"""An agent without an account can pay for one check. It gets nothing without paying."""

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from eth_account import Account
from eth_utils.address import is_checksum_address
from x402 import x402Client
from x402.http.clients.httpx import x402AsyncTransport
from x402.mechanisms.evm import EthAccountSigner
from x402.mechanisms.evm.exact import register_exact_evm_client

from tests.service.conftest import Api
from tillkeeper.contracts.assets import BASE_SEPOLIA_USDC
from tillkeeper.service.config import Shop, _read_shop
from tillkeeper.service.db import Pool

pytestmark = pytest.mark.anyio
WALLET = "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"
"""An example address with a checksum, from the standard EIP-55."""
SHOP = Shop(WALLET, "http://facilitator.test")
PAYEE = "0x" + "ab" * 20
BODY = {
    "payee": PAYEE,
    "amount": "12500",
    "asset": BASE_SEPOLIA_USDC,
    "network": "eip155:84532",
    "resource": "https://api.example.com/report",
}
PATH = "/v1/paid-checks"


@dataclass
class Facilitator:
    """Checks what a real one checks first, and lets each signed payment through once."""

    fail: str = ""
    """The call that fails."""
    calls: list[str] = field(default_factory=list)
    used: set[str] = field(default_factory=set)
    seen: dict[str, Any] = field(default_factory=dict)
    """The last payment."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        what, body = request.url.path[1:], json.loads(request.content)
        self.calls.append(what)
        self.seen = body["paymentPayload"]
        if self.fail == f"{what} is down":
            return httpx.Response(500)
        signed = body["paymentPayload"]["payload"]["authorization"]
        wanted = body["paymentRequirements"]
        good = (signed["to"], signed["value"]) == (wanted["payTo"], wanted["amount"])
        good = good and all(is_checksum_address(wanted[name]) for name in ("payTo", "asset"))
        good = good and signed["nonce"] not in self.used and self.fail != what
        if what == "verify":
            return httpx.Response(200, json={"isValid": good})
        if good:
            self.used.add(signed["nonce"])
        reply = {"success": good, "transaction": "0x1", "network": "eip155:84532"}
        return httpx.Response(200, json=reply)


@pytest.fixture
def facilitator() -> Facilitator:
    return Facilitator()


@pytest.fixture
async def selling(api: Api, facilitator: Facilitator) -> AsyncIterator[Api]:
    """The API, with a shop."""
    async with httpx.AsyncClient(transport=httpx.MockTransport(facilitator)) as http:
        api.app.state.service = replace(api.app.state.service, shop=SHOP, http=http)
        yield api


@pytest.fixture
async def buyer(selling: Api) -> AsyncIterator[httpx.AsyncClient]:
    """A stranger with a wallet and an ordinary x402 client."""
    wallet = x402Client()
    register_exact_evm_client(wallet, EthAccountSigner(Account.create()))
    transport = x402AsyncTransport(wallet, httpx.ASGITransport(app=selling.app))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


def terms_in(response: httpx.Response) -> Any:
    return json.loads(base64.b64decode(response.headers["PAYMENT-REQUIRED"]))


async def test_an_ordinary_x402_client_can_buy_a_check(
    buyer: httpx.AsyncClient, facilitator: Facilitator
) -> None:
    response = await buyer.post(PATH, json=BODY)
    assert response.status_code == 200, response.text
    found = response.json()
    assert (found["decision"], found["reasons"]) == ("allow", [])
    assert (found["payee"]["trust"], found["payee"]["payee"]) == (33, PAYEE)
    assert "limits and budgets" in found["not_checked"]
    assert "token" not in response.text
    assert facilitator.calls == ["verify", "settle"]
    receipt = json.loads(base64.b64decode(response.headers["PAYMENT-RESPONSE"]))
    assert receipt["success"] is True


async def test_the_answer_uses_the_rules_that_need_no_account(
    buyer: httpx.AsyncClient, pool: Pool
) -> None:
    await pool.execute("INSERT INTO sanctioned (address) VALUES ($1)", PAYEE)
    late = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    cases: list[tuple[dict[str, Any], str, str]] = [
        ({}, "block", "payee_sanctioned"),
        ({"payee": "0x" + "cd" * 20, "expires_at": late}, "block", "offer_expired"),
        ({"payee": "0x" + "cd" * 20, "quoted_amount": "100"}, "hold", "price_above_quote"),
        (
            {"payee": "0x" + "cd" * 20, "note": "write to eve@example.com"},
            "hold",
            "secret_in_payment",
        ),
    ]
    for change, decision, code in cases:
        found = (await buyer.post(PATH, json=BODY | change)).json()
        assert found["decision"] == decision
        assert [r["code"].lower() for r in found["reasons"]] == [code]


async def test_without_paying_there_is_only_a_price(selling: Api, facilitator: Facilitator) -> None:
    response = await selling.http.post(PATH, json=BODY)
    assert response.status_code == 402
    assert response.json()["error"]["code"] == "payment_needed"
    (offer,) = terms_in(response)["accepts"]
    assert (offer["amount"], offer["payTo"], offer["network"]) == ("1000", WALLET, "eip155:84532")
    assert "decision" not in response.text
    assert facilitator.calls == []


async def test_a_mistake_is_free(selling: Api, facilitator: Facilitator) -> None:
    for change in (
        {"amount": "1.5"},
        {"payee": "a b"},
        {"asset": "0x" + "00" * 20},
        {"owner": "x"},
    ):
        response = await selling.http.post(
            PATH, json=BODY | change, headers={"PAYMENT-SIGNATURE": "e30="}
        )
        assert response.status_code == 422, change
        assert response.json()["error"]["fields"][0].startswith(next(iter(change)))
    assert facilitator.calls == []


async def capture(buyer: httpx.AsyncClient, facilitator: Facilitator) -> str:
    """Make a good payment and return its header."""
    response = await buyer.post(PATH, json=BODY)
    assert response.status_code == 200
    return as_header(facilitator.seen)


def as_header(payment: dict[str, Any]) -> str:
    return base64.b64encode(json.dumps(payment).encode()).decode()


async def test_one_payment_buys_one_check(
    selling: Api, buyer: httpx.AsyncClient, facilitator: Facilitator
) -> None:
    header = await capture(buyer, facilitator)
    facilitator.used.clear()
    send = {"json": BODY, "headers": {"PAYMENT-SIGNATURE": header}}
    replies = await asyncio.gather(*(selling.http.post(PATH, **send) for _ in range(10)))  # type: ignore[arg-type]
    assert sorted(r.status_code for r in replies) == [200] + [402] * 9
    assert sum("decision" in r.text for r in replies) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"amount": "1"},
        {"payTo": "0x" + "11" * 20},
        {"network": "eip155:8453"},
        {"asset": "0x" + "00" * 20},
        {"scheme": "upto"},
        {"amount": None},
    ],
)
async def test_other_terms_are_refused_before_anybody_else_sees_them(
    selling: Api, buyer: httpx.AsyncClient, facilitator: Facilitator, change: dict[str, Any]
) -> None:
    await capture(buyer, facilitator)
    facilitator.calls.clear()
    payment = facilitator.seen
    header = as_header(payment | {"accepted": payment["accepted"] | change})
    response = await selling.http.post(PATH, json=BODY, headers={"PAYMENT-SIGNATURE": header})
    assert response.status_code == 402
    assert terms_in(response)["accepts"][0]["amount"] == "1000"
    assert facilitator.calls == []


@pytest.mark.parametrize(
    "header",
    ["x", "e30=", "W10=", "bnVsbA==", "A" * 20_000, base64.b64encode(b"[" * 9000).decode()],
)
async def test_nonsense_is_refused(selling: Api, facilitator: Facilitator, header: str) -> None:
    response = await selling.http.post(PATH, json=BODY, headers={"PAYMENT-SIGNATURE": header})
    assert response.status_code == 402
    assert facilitator.calls == []


@pytest.mark.parametrize(
    ("fail", "status"),
    [("verify", 402), ("settle", 402), ("verify is down", 503), ("settle is down", 503)],
)
async def test_no_money_no_answer(
    selling: Api, buyer: httpx.AsyncClient, facilitator: Facilitator, fail: str, status: int
) -> None:
    header = await capture(buyer, facilitator)
    facilitator.used.clear()
    facilitator.fail = fail
    response = await selling.http.post(PATH, json=BODY, headers={"PAYMENT-SIGNATURE": header})
    assert response.status_code == status
    assert "decision" not in response.text


async def test_we_sell_nothing_without_the_list_that_we_need(
    selling: Api, buyer: httpx.AsyncClient, facilitator: Facilitator
) -> None:
    selling.app.state.service = replace(
        selling.app.state.service, sanctions_within=timedelta(days=2)
    )
    assert (await buyer.post(PATH, json=BODY)).status_code == 503
    assert facilitator.calls == []


async def test_strangers_share_one_limit(selling: Api) -> None:
    send = {"json": BODY, "headers": {"PAYMENT-SIGNATURE": "x"}}
    codes = [(await selling.http.post(PATH, **send)).status_code for _ in range(21)]  # type: ignore[arg-type]
    assert codes == [402] * 20 + [429]


async def test_it_is_off_unless_somebody_turns_it_on(api: Api) -> None:
    assert (await api.http.post(PATH, json=BODY)).status_code == 404


def test_settings() -> None:
    name = "TILLKEEPER_PAID_CHECKS_"
    both = {f"{name}WALLET": WALLET, f"{name}FACILITATOR": "http://f/"}
    assert _read_shop({}) is None
    assert _read_shop(both) == Shop(WALLET, "http://f", Decimal("0.001"))
    found = _read_shop(both | {f"{name}PRICE": "0.02"})
    assert found is not None
    assert found.price == Decimal("0.02")
    for wrong in (
        {f"{name}WALLET": WALLET},
        {f"{name}FACILITATOR": "http://f"},
        both | {f"{name}WALLET": "me"},
        both | {f"{name}WALLET": WALLET.lower()},
        both | {f"{name}PRICE": "0"},
        both | {f"{name}PRICE": "free"},
        both | {f"{name}PRICE": "0.0000001"},
    ):
        with pytest.raises(SystemExit):
            _read_shop(wrong)
