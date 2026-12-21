"""Money is freed only when the payment can never happen."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from tests.service.conftest import AGENT, PERSON, POLICY, TimeMachine
from tillkeeper.contracts import PaymentRequest
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.owner import OwnerActions
from tillkeeper.service.settle import AT_ONCE, EvmChain, Settler, Signed

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]


@dataclass
class FakeSigner:
    signed: Signed | None
    asked: list[str] = field(default_factory=list)

    async def look_up(self, token_id: str) -> Signed:
        self.asked.append(token_id)
        if self.signed is None:
            raise httpx.ConnectError("the signer is down")
        return self.signed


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
        (FakeSigner(signed(LONG_AGO)), FakeChain(True), "spent"),
        (FakeSigner(signed(LONG_AGO)), FakeChain(False), "released"),
        (FakeSigner(signed(LONG_AGO)), FakeChain(None), "held"),
        (FakeSigner(signed(JUST_NOW)), FakeChain(False), "held"),
        (FakeSigner(signed(LATER)), FakeChain(False), "held"),
        (FakeSigner(signed(LONG_AGO)), None, "spent"),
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
        async def look_up(self, token_id: str) -> Signed:
            if token_id in stuck:
                raise httpx.ConnectError("no answer")
            return Signed(False)

    await time_passes(timedelta(minutes=10))
    settler = Settler(pool, OneWorks(), None)
    assert await settler.run_once() == 1
    done = await pool.fetchval("SELECT decision_id FROM ledger WHERE state = 'released'")
    assert done == new.decision_id
    assert await settler.run_once() == 0, "the stuck ones wait before the next try"


async def test_the_node_is_asked_the_right_question() -> None:
    seen: list[dict[str, object]] = []

    def node(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"result": "0x" + "0" * 63 + "1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(node)) as http:
        assert await EvmChain(http, {"eip155:84532": "http://node"}).was_paid(signed(LONG_AGO))
    params = seen[0]["params"]
    assert params == [
        {"to": "0x" + "2" * 40, "data": "0xe94a0102" + "0" * 24 + "1" * 40 + "3" * 64},
        "latest",
    ]


@pytest.mark.parametrize("answer", [{"error": {"code": 1}}, {"result": "0x"}])
async def test_a_strange_answer_from_the_node_frees_nothing(answer: dict[str, object]) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=answer))
    async with httpx.AsyncClient(transport=transport) as http:
        with pytest.raises((KeyError, ValueError)):
            await EvmChain(http, {"eip155:84532": "http://node"}).was_paid(signed(LONG_AGO))
