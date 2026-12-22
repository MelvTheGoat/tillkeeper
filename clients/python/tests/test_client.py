"""The client pays only what was approved, and nothing at all when something goes wrong."""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta

import httpx
import pytest
from tillkeeper_client import CannotPay, NoAnswer, PaymentBlocked, PaymentHeld, Tillkeeper
from tillkeeper_client.client import _SignedByTillkeeper
from x402 import x402Client
from x402.schemas import PaymentRequired, PaymentRequirements

from clients.python.tests.conftest import SIGNED, TRICK, World, decode

pytestmark = pytest.mark.anyio
URL = "https://shop.example/report?day=1"


@pytest.fixture
async def keeper(world: World) -> AsyncIterator[Tillkeeper]:
    async with world.keeper() as keeper:
        yield keeper


@pytest.fixture
async def http(keeper: Tillkeeper, world: World) -> AsyncIterator[httpx.AsyncClient]:
    async with keeper.httpx(httpx.MockTransport(world.shop)) as http:
        yield http


async def test_an_allowed_payment_is_signed_and_sent(world: World, http: httpx.AsyncClient) -> None:
    reply = await http.get(URL)
    assert reply.json() == {"content": "the goods"}
    [check], [signed] = world.checks, world.signed
    assert (check["owner"], check["agent"], check["amount"]) == ("acme", "bot", "1000")
    assert signed["token"] == f"token-{check['retry_key']}"
    assert signed["payment"]["amount"] == "1000"
    sent = decode(world.shop_requests[1].headers["payment-signature"])
    assert sent["payload"] == SIGNED
    assert world.outcomes == ["delivered"]


async def test_the_check_uses_the_real_address_not_the_claimed_one(
    world: World, http: httpx.AsyncClient
) -> None:
    await http.get(URL)
    assert world.checks[0]["resource"] == URL
    assert world.signed[0]["payment"]["resource"] == URL


async def test_a_blocked_payment_is_never_signed(world: World, http: httpx.AsyncClient) -> None:
    world.answers = ["block"]
    with pytest.raises(PaymentBlocked, match="The answer is block") as caught:
        await http.get(URL)
    assert TRICK not in str(caught.value), "the seller's words must not reach the agent this way"
    assert not world.signed
    assert len(world.shop_requests) == 1


async def test_a_held_payment_goes_on_with_the_same_key(
    world: World, http: httpx.AsyncClient
) -> None:
    world.answers = ["hold"]
    for _ in range(2):
        with pytest.raises(PaymentHeld):
            await http.get(URL)
    [key] = world.by_key
    world.by_key[key] = "allow"
    assert (await http.get(URL)).status_code == 200
    assert {check["retry_key"] for check in world.checks} == {key}
    world.answers = ["allow"]
    await http.get(URL)
    assert len(world.by_key) == 2, "the next order is a new payment"


async def test_two_orders_at_once_are_two_payments(world: World, http: httpx.AsyncClient) -> None:
    await asyncio.gather(*(http.get(URL) for _ in range(10)))
    assert len(world.by_key) == 10
    assert len({s["token"] for s in world.signed}) == 10


async def test_it_can_wait_for_a_person(world: World) -> None:
    world.answers = ["hold"]

    async def say_yes() -> None:
        while not world.by_key:
            await asyncio.sleep(0.01)
        world.by_key = dict.fromkeys(world.by_key, "allow")

    async with (
        world.keeper(wait_for_person=timedelta(seconds=5)) as keeper,
        keeper.httpx(httpx.MockTransport(world.shop)) as http,
    ):
        reply, _ = await asyncio.gather(http.get(URL), say_yes())
    assert reply.status_code == 200


class Patient:
    """A seller, and a person who says yes after a while."""

    def __init__(self, world: World, *prices: dict[str, str]) -> None:
        self.world, self.prices = world, list(prices)
        world.answers = ["hold", "block"]
        world.offers = [world.offer(amount="5000")]

    async def buy(self) -> httpx.Response:
        settings = {"wait_for_person": timedelta(seconds=5)}
        async with (
            self.world.keeper(**settings) as keeper,
            keeper.httpx(httpx.MockTransport(self.world.shop)) as http,
        ):
            reply, _ = await asyncio.gather(http.get(URL), self._say_yes())
        return reply

    async def _say_yes(self) -> None:
        while not self.world.by_key:
            await asyncio.sleep(0.01)
        self.world.offers = [self.world.offer(**price) for price in self.prices]
        self.world.by_key = dict.fromkeys(self.world.by_key, "allow")


@pytest.mark.parametrize("amount", ["5000", "4000"])
async def test_after_a_wait_the_price_is_asked_again(world: World, amount: str) -> None:
    reply = await Patient(world, {"amount": amount}).buy()
    assert reply.status_code == 200
    assert [s["payment"]["amount"] for s in world.signed] == [amount]
    assert len(world.checks) == 1, "the person already said yes to this order"
    unpaid = [r for r in world.shop_requests if "payment-signature" not in r.headers]
    assert len(unpaid) == 2


@pytest.mark.parametrize(
    "change",
    [{"amount": "5001"}, {"amount": "5000", "payTo": "0x" + "cd" * 20}],
    ids=["a higher price", "another payee"],
)
async def test_a_yes_does_not_cover_a_worse_offer(world: World, change: dict[str, str]) -> None:
    with pytest.raises(PaymentBlocked):
        await Patient(world, change).buy()
    assert not world.signed
    assert len(world.checks) == 2, "it is a new payment, with a check of its own"


async def test_the_allowance_is_only_for_when_tillkeeper_is_down(
    world: World, http: httpx.AsyncClient
) -> None:
    world.allowance = "al1.x.y"
    await http.get(URL)
    assert "allowance" not in world.signed[0]
    world.core_is_down = True
    reply = await http.get(URL)
    assert reply.status_code == 200
    paid = world.signed[1]
    assert paid["allowance"] == "al1.x.y"
    assert "token" not in paid
    assert paid["payment"]["retry_key"] != world.signed[0]["payment"]["retry_key"]
    await http.get(URL)
    assert len({s["payment"]["retry_key"] for s in world.signed}) == 3, "each order is a new one"


@pytest.mark.parametrize("status", [500, 502, 503])
async def test_a_broken_tillkeeper_counts_as_down(
    world: World, http: httpx.AsyncClient, status: int
) -> None:
    world.allowance = "al1.x.y"
    await http.get(URL)
    world.core_status = status
    await http.get(URL)
    assert "allowance" in world.signed[1]


@pytest.mark.parametrize("answer", ["hold", "block"])
async def test_a_no_stays_a_no_when_tillkeeper_goes_down(
    world: World, http: httpx.AsyncClient, answer: str
) -> None:
    world.allowance = "al1.x.y"
    world.answers = [answer]
    with pytest.raises((PaymentHeld, PaymentBlocked)):
        await http.get(URL)
    world.core_is_down = True
    with pytest.raises(NoAnswer):
        await http.get(URL)
    assert not world.signed


async def test_nonsense_and_refusals_do_not_open_the_allowance(
    world: World, http: httpx.AsyncClient
) -> None:
    world.allowance = "al1.x.y"
    await http.get(URL)
    world.core_talks_nonsense = True
    with pytest.raises(CannotPay):
        await http.get(URL)
    assert len(world.signed) == 1


async def test_a_payment_that_the_allowance_does_not_cover_goes_on_later(
    world: World, http: httpx.AsyncClient
) -> None:
    world.allowance = "al1.x.y"
    await http.get(URL)
    world.core_is_down, world.signer_error = True, "not_in_allowance"
    with pytest.raises(CannotPay) as caught:
        await http.get(URL)
    assert caught.value.code == "not_in_allowance"
    world.core_is_down, world.signer_error = False, None
    await http.get(URL)
    assert world.signed[1]["token"] == f"token-{world.checks[1]['retry_key']}"


async def test_the_program_gets_a_decision_for_a_payment_from_the_allowance(
    world: World, keeper: Tillkeeper
) -> None:
    world.allowance = "al1.x.y"
    await keeper.check(retry_key="first")
    world.core_is_down = True
    required = PaymentRequired(accepts=[PaymentRequirements.model_validate(world.offer())])
    _, decision_id = await keeper.pay(required, URL)
    assert decision_id == "dec_" + "5a" * 12


@pytest.mark.parametrize("trouble", ["core_is_down", "core_talks_nonsense"])
async def test_no_answer_means_no_payment(
    world: World, http: httpx.AsyncClient, trouble: str
) -> None:
    setattr(world, trouble, True)
    with pytest.raises(CannotPay, match="Tillkeeper"):
        await http.get(URL)
    assert not world.signed
    setattr(world, trouble, False)
    assert (await http.get(URL)).status_code == 200


@pytest.mark.parametrize("part", ["decision", "decision_id", "reasons", "approval_token"])
async def test_an_answer_with_a_missing_part_pays_nothing(
    world: World, http: httpx.AsyncClient, part: str
) -> None:
    world.core_forgets = part
    with pytest.raises(CannotPay):
        await http.get(URL)
    assert not world.signed


async def test_the_signer_can_still_refuse(world: World, http: httpx.AsyncClient) -> None:
    world.signer_error = "token_used"
    with pytest.raises(CannotPay) as caught:
        await http.get(URL)
    assert caught.value.code == "token_used"
    assert len(world.shop_requests) == 1


async def test_a_seller_that_takes_the_money_and_fails_is_reported(
    world: World, http: httpx.AsyncClient
) -> None:
    world.shop_status = 500
    assert (await http.get(URL)).status_code == 500
    assert world.outcomes == ["not_delivered"]
    world.shop_status = 200
    await http.get(URL)
    assert world.outcomes == ["not_delivered", "delivered"]


async def test_offers_we_cannot_sign_are_skipped(world: World, http: httpx.AsyncClient) -> None:
    permit = world.offer(amount="1", extra={"assetTransferMethod": "permit2"})
    world.offers = [permit, world.offer(scheme="upto", amount="2"), world.offer(amount="3")]
    await http.get(URL)
    assert [check["amount"] for check in world.checks] == ["3"]


async def test_what_the_program_says_about_a_payment(
    world: World, keeper: Tillkeeper, http: httpx.AsyncClient
) -> None:
    about = {"task": "Buy the report", "payee_source": "web_page", "retry_key": "order-7"}
    with keeper.about(**about, quoted_amount=9000):
        await http.get(URL)
    await http.get(URL)
    first, second = world.checks
    assert (first["task"], first["payee_source"]) == ("Buy the report", "web_page")
    assert (first["retry_key"], first["quoted_amount"]) == ("order-7", "9000")
    assert not {"task", "quoted_amount"} & set(second)
    assert second["retry_key"] != "order-7"


async def test_it_fits_into_an_x402_client_you_already_have(
    world: World, keeper: Tillkeeper
) -> None:
    client = keeper.attach(x402Client())
    offer = PaymentRequirements.model_validate(world.offer())
    paid = await client.create_payment_payload(PaymentRequired(accepts=[offer]))
    assert paid.payload == SIGNED
    assert len(world.checks) == 1


async def test_nothing_is_signed_without_a_check(world: World, keeper: Tillkeeper) -> None:
    offer = PaymentRequirements.model_validate(world.offer())
    with pytest.raises(CannotPay, match="not checked"):
        _SignedByTillkeeper(keeper).create_payment_payload(offer)
    assert not world.signed


async def test_the_token_is_not_shown_in_logs(world: World, keeper: Tillkeeper) -> None:
    decision = await keeper.check(retry_key="k")
    assert decision.token == "token-k"  # noqa: S105 - made up
    assert "token-k" not in repr(decision)
    assert "approval_token" not in decision.data
