"""Money is freed only when the payment can never happen."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tests.service.conftest import AGENT, PERSON, POLICY, TimeMachine
from tillkeeper.contracts import PaymentRequest
from tillkeeper.service.allowance import FromAllowance
from tillkeeper.service.checks import Checks
from tillkeeper.service.config import Settings, SignerAddress, _read_signers
from tillkeeper.service.db import Pool
from tillkeeper.service.owner import OwnerActions
from tillkeeper.service.settle import AT_ONCE, EvmChain, Settler, Signed, Signers

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]


@dataclass
class FakeSigner:
    signed: Signed | timedelta | None
    """With a time, it signed, and the signature ran out that long ago when it is asked."""
    asked: list[str] = field(default_factory=list)

    async def look_up(self, owner: str, token_id: str) -> Signed:
        self.asked.append(token_id)
        if self.signed is None:
            raise httpx.ConnectError("the signer is down")
        return signed(self.signed) if isinstance(self.signed, timedelta) else self.signed


@dataclass
class FakeChain:
    paid: bool | None

    async def was_paid(self, signed: Signed) -> bool:
        if self.paid is None:
            raise httpx.ConnectError("the node is down")
        return self.paid


def signed(ago: timedelta) -> Signed:
    end = int((datetime.now(UTC) - ago).timestamp())
    return Signed(True, "0x" + "1" * 40, "0x" + "2" * 40, "eip155:84532", "0x" + "3" * 64, end)


LONG_AGO, JUST_NOW, LATER = timedelta(minutes=5), timedelta(seconds=5), timedelta(minutes=-1)


@pytest.mark.parametrize(
    ("signer", "chain", "state"),
    [
        (FakeSigner(Signed(False)), FakeChain(None), "released"),
        (FakeSigner(LONG_AGO), FakeChain(True), "spent"),
        (FakeSigner(LONG_AGO), FakeChain(False), "released"),
        (FakeSigner(LONG_AGO), FakeChain(None), "held"),
        (FakeSigner(JUST_NOW), FakeChain(False), "held"),
        (FakeSigner(LATER), FakeChain(False), "held"),
        (FakeSigner(LONG_AGO), None, "spent"),
        (FakeSigner(None), FakeChain(False), "held"),
        (None, None, "spent"),
    ],
    ids=[
        "never signed",
        "paid",
        "signature expired unused",
        "node down",
        "signature only just expired",
        "signature still valid",
        "nobody to ask about the chain",
        "signer down",
        "no signer",
    ],
)
async def test_how_a_payment_ends(
    checks: Checks,
    pay: Pay,
    pool: Pool,
    time_passes: TimeMachine,
    signer: FakeSigner | None,
    chain: FakeChain | None,
    state: str,
) -> None:
    decision = await checks.check(AGENT, pay(0.5))
    await time_passes(timedelta(minutes=10))
    settler = Settler(pool, signer, chain)
    assert await settler.run_once() == (state != "held")
    assert await pool.fetchval("SELECT state FROM ledger") == state
    log = await pool.fetch("SELECT kind FROM events WHERE decision_id = $1", decision.decision_id)
    assert [e["kind"] for e in log][1:] == ([] if state == "held" else [f"money_{state}"])


async def test_our_signer_cannot_free_the_money_of_a_card_payment(
    checks: Checks, owner: OwnerActions, pay: Pay, pool: Pool, time_passes: TimeMachine
) -> None:
    card = 'assets = [{ network = "card", asset = "USD" }, '
    await owner.set_policy(PERSON, POLICY.replace("assets = [", card))
    paid = pay(network="card", asset="USD", amount="50", payee="merchant-1234567890")
    decision = await checks.check(AGENT, paid)
    assert decision.decision == "allow"
    settler = Settler(pool, FakeSigner(Signed(False)), FakeChain(False))
    await settler.look_now(decision.decision_id)
    await time_passes(timedelta(minutes=10))
    await settler.run_once()
    assert await pool.fetchval("SELECT state FROM ledger") == "spent"


async def test_a_live_token_is_left_alone(checks: Checks, pay: Pay, pool: Pool) -> None:
    await checks.check(AGENT, pay(0.5))
    signer = FakeSigner(Signed(False))
    assert await Settler(pool, signer, None).run_once() == 0
    assert signer.asked == [], "asking would cancel the token"


async def test_stuck_payments_do_not_hold_up_the_others(
    checks: Checks, owner: OwnerActions, pay: Pay, pool: Pool, time_passes: TimeMachine
) -> None:
    """The oldest payments cannot be settled. The newest one still is, in the same run."""
    await owner.set_policy(PERSON, POLICY.replace('"3.00"', '"9.00"'))
    old = [await checks.check(AGENT, pay(0.01)) for _ in range(AT_ONCE + 5)]
    new = await checks.check(AGENT, pay(0.02))
    stuck = {
        row["token_id"]
        for row in await pool.fetch(
            "SELECT token_id FROM ledger WHERE decision_id = ANY($1)", [d.decision_id for d in old]
        )
    }

    class OneWorks:
        async def look_up(self, owner: str, token_id: str) -> Signed:
            if token_id in stuck:
                raise httpx.ConnectError("no answer")
            return Signed(False)

    await time_passes(timedelta(minutes=10))
    settler = Settler(pool, OneWorks(), None)
    assert await settler.run_once() == 1
    done = await pool.fetchval("SELECT decision_id FROM ledger WHERE state = 'released'")
    assert done == new.decision_id
    assert await settler.run_once() == 0, "the stuck ones wait before the next try"


def node_that_says(
    used: str, block_time: int, seen: list[Any], chain_id: int = 84532
) -> httpx.MockTransport:
    """Pretend to be a blockchain node."""

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body["params"])
        if body["method"] == "eth_chainId":
            return httpx.Response(200, json={"result": hex(chain_id)})
        if body["method"] == "eth_getBlockByNumber":
            block = {"number": "0x10", "timestamp": hex(block_time)}
            return httpx.Response(200, json={"result": block})
        return httpx.Response(200, json={"result": used})

    return httpx.MockTransport(answer)


async def was_paid(transport: httpx.MockTransport, payment: Signed) -> bool:
    async with httpx.AsyncClient(transport=transport) as http:
        return await EvmChain(http, {"eip155:84532": "http://node"}).was_paid(payment)


YES, NO = "0x" + "0" * 63 + "1", "0x" + "0" * 64


async def test_the_node_is_asked_the_right_question() -> None:
    seen: list[Any] = []
    payment = signed(LONG_AGO)
    assert payment.valid_before is not None
    assert await was_paid(node_that_says(YES, payment.valid_before + 1, seen), payment)
    question = {"to": "0x" + "2" * 40, "data": "0xe94a0102" + "0" * 24 + "1" * 40 + "3" * 64}
    assert seen == [[], ["latest", False], [question, "0x10"]]


async def test_a_node_that_is_behind_cannot_free_money() -> None:
    payment = signed(LONG_AGO)
    end = payment.valid_before
    assert end is not None
    assert not await was_paid(node_that_says(NO, end + 1, []), payment)
    with pytest.raises(ValueError, match="behind"):
        await was_paid(node_that_says(NO, end, []), payment)
    assert await was_paid(node_that_says(YES, end - 100, []), payment), "paid is paid"


async def test_a_node_of_another_network_cannot_free_money() -> None:
    payment = signed(LONG_AGO)
    assert payment.valid_before is not None
    other = node_that_says(NO, payment.valid_before + 1, [], chain_id=1)
    with pytest.raises(ValueError, match="another network"):
        await was_paid(other, payment)


@pytest.mark.parametrize("answer", [{"error": {"code": 1}}, {"result": "0x"}, {"result": None}])
async def test_a_strange_answer_from_the_node_frees_nothing(answer: dict[str, object]) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=answer))
    with pytest.raises((KeyError, ValueError, TypeError)):
        await was_paid(transport, signed(LONG_AGO))


@pytest.mark.parametrize(
    ("signer", "chain", "state"),
    [
        (FakeSigner(Signed(False)), FakeChain(None), "released"),
        (FakeSigner(LATER), FakeChain(True), "spent"),
        (FakeSigner(LATER), FakeChain(False), "held"),
        (FakeSigner(LATER), FakeChain(None), "held"),
        (FakeSigner(None), FakeChain(True), "held"),
        (None, FakeChain(True), "held"),
    ],
    ids=["never signed", "paid", "not paid yet", "node down", "signer down", "no signer"],
)
async def test_a_payment_that_is_said_to_have_failed_is_looked_up_at_once(
    checks: Checks,
    pay: Pay,
    pool: Pool,
    signer: FakeSigner | None,
    chain: FakeChain,
    state: str,
) -> None:
    decision = await checks.check(AGENT, pay(0.3))
    await Settler(pool, signer, chain).look_now(decision.decision_id)
    assert await pool.fetchval("SELECT state FROM ledger") == state


async def test_each_owner_can_have_a_wallet_of_their_own(tmp_path: Path) -> None:
    """The wrong signer would say "never used", and we would give back money that was paid."""
    file = tmp_path / "signers.json"
    file.write_text('{"acme": {"url": "http://acme-signer", "secret": "a"}}')
    settings = Settings("", "", Ed25519PrivateKey.generate(), signers=_read_signers(str(file)))
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append((str(request.url), request.headers["authorization"]))
        if "allowance" in request.url.path:
            told = dict.fromkeys(FromAllowance.__dataclass_fields__, "1") | {"owner": "beta"}
            return httpx.Response(200, json=[told])
        return httpx.Response(200, json={"used": False})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        signers = Signers(http, settings)
        assert await signers.look_up("acme", "tok_1") == Signed(False)
        assert await signers.look_up("beta", "tok_2") is None, "we know no signer for beta"
        shared = replace(settings, signer=SignerAddress("http://shared", "s"))
        both = Signers(http, shared)
        await both.look_up("beta", "tok_2")
        own, rest = both
        with pytest.raises(ValueError, match="somebody else"):
            await own.from_allowances(0)
        assert [paid.owner for paid in await rest.from_allowances(0)] == ["beta"]
    assert asked[:2] == [
        ("http://acme-signer/tokens/tok_1?owner=acme", "Bearer a"),
        ("http://shared/tokens/tok_2?owner=beta", "Bearer s"),
    ]


async def test_without_a_signer_for_this_owner_the_money_counts_as_spent(
    checks: Checks, pay: Pay, pool: Pool, time_passes: TimeMachine
) -> None:
    await checks.check(AGENT, pay(0.02))
    await time_passes(timedelta(minutes=10))
    async with httpx.AsyncClient() as http:
        signers = Signers(http, Settings("", "", Ed25519PrivateKey.generate()))
        assert await Settler(pool, signers, None).run_once() == 1
    assert await pool.fetchval("SELECT state FROM ledger") == "spent"


def test_a_broken_list_of_signers_shows_no_secrets(tmp_path: Path) -> None:
    file = tmp_path / "signers.json"
    file.write_text('{"acme": {"url": 7, "secret": "do-not-show"}}')
    with pytest.raises(SystemExit, match=r"acme\.url") as error:
        _read_signers(str(file))
    assert "do-not-show" not in str(error.value)
