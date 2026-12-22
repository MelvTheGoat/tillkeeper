"""When Tillkeeper is down: small payments, to known payees only, and all of them are counted."""

import secrets
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import closing
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from eth_account import Account
from tillkeeper_signer.app import make_app
from tillkeeper_signer.signer import Payment, Refused, Signer, UsedTokens
from tillkeeper_signer.token import Allowance, read_allowance

from tests.service.conftest import AGENT, HELPER, PERSON, POLICY, SHOP, USDC, Api, spent
from tillkeeper.contracts import BASE_SEPOLIA, PaymentRequest, ScoredBy
from tillkeeper.contracts.token import MOST_PAYEES
from tillkeeper.service.allowance import collect, give
from tillkeeper.service.checks import Checks
from tillkeeper.service.config import SignerAddress
from tillkeeper.service.db import Pool, log_event
from tillkeeper.service.login import AgentCaller
from tillkeeper.service.owner import OwnerActions, Stop, StopKind, read_budget
from tillkeeper.service.settle import SignerClient

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]
OTHER = "0x" + "cd" * 20
ON = '\nwhen_down = { allow_known_payees = true, per_payment = "0.02", total = "0.05" }'
WITH_ALLOWANCE = POLICY.replace('currency = "USD"', f'currency = "USD"{ON}')


_REFUSED = (
    "INSERT INTO questions VALUES ('q', 'acme', {}, 1, 1, 'refused', now(), 'ada',"
    " now() + interval '1 hour')"
)


@pytest.fixture
async def _on(owner: OwnerActions) -> None:
    await owner.set_policy(PERSON, WITH_ALLOWANCE)


@pytest.fixture
def signer(token_key: Ed25519PrivateKey, tmp_path: Path) -> Iterator[Signer]:
    with closing(UsedTokens(tmp_path / "tokens.db")) as used:
        yield Signer(Account.create(), token_key.public_key(), used)


@pytest.fixture
async def link(signer: Signer) -> AsyncIterator[SignerClient]:
    transport = httpx.ASGITransport(app=make_app(signer, "core"))
    async with httpx.AsyncClient(transport=transport) as http:
        yield SignerClient(http, SignerAddress("http://signer", "core"))


async def _pay_often(pool: Pool, payee: str = SHOP, *names: str) -> None:
    for days in (3, 2, 1.5):
        await spent(pool, days, 0.01, *names, payee=payee)


async def _get(pool: Pool, key: Ed25519PrivateKey, agent: AgentCaller = AGENT) -> Allowance | None:
    reply = await give(pool, key, agent)
    if reply.allowance is None:
        return None
    return read_allowance(reply.allowance, key.public_key(), reply.renew_at.timestamp())


def _order(**changes: Any) -> Payment:
    order: dict[str, Any] = {
        "network": BASE_SEPOLIA,
        "asset": USDC,
        "payee": SHOP,
        "amount": "20000",
        "resource": "https://shop.example/a",
        "max_timeout_seconds": 60,
        "retry_key": secrets.token_hex(8),
    }
    return Payment(**(order | changes))


async def test_there_is_none_unless_the_owner_turns_it_on(
    pool: Pool, token_key: Ed25519PrivateKey
) -> None:
    await _pay_often(pool)
    assert await _get(pool, token_key) is None


@pytest.mark.usefixtures("_on")
async def test_it_holds_what_the_owner_approved(pool: Pool, token_key: Ed25519PrivateKey) -> None:
    await _pay_often(pool)
    found = await _get(pool, token_key)
    assert found is not None
    assert (found.owner, found.agent, found.payees) == ("acme", "research-bot", [SHOP])
    assert (found.per_payment, found.total) == ("20000", "50000")
    assert found.expires_at - found.issued_at == 3600


@pytest.mark.usefixtures("_on")
async def test_there_is_none_if_we_need_a_fresh_sanctions_list_and_have_none(
    pool: Pool, token_key: Ed25519PrivateKey
) -> None:
    await _pay_often(pool)
    assert (await give(pool, token_key, AGENT)).allowance is not None
    assert (await give(pool, token_key, AGENT, timedelta(days=2))).allowance is None


@pytest.mark.usefixtures("_on")
@pytest.mark.parametrize(
    ("days", "agent"),
    [([3, 2], "research-bot"), ([0.5, 0.4, 0.3], "research-bot"), ([3, 2, 1.5], "search-helper")],
    ids=["paid too few times", "known for too short", "paid by another agent"],
)
async def test_a_payee_must_be_known(
    pool: Pool, token_key: Ed25519PrivateKey, days: list[float], agent: str
) -> None:
    for ago in days:
        await spent(pool, ago, 0.01, agent)
    assert await _get(pool, token_key) is None


@pytest.mark.usefixtures("_on")
@pytest.mark.parametrize("outcome", ["not_delivered", "worse_than_agreed", "payment_failed"])
async def test_one_complaint_is_enough_to_leave_a_payee_out(
    pool: Pool, token_key: Ed25519PrivateKey, outcome: str
) -> None:
    await _pay_often(pool)
    await _pay_often(pool, OTHER)
    await pool.execute(
        "UPDATE decisions SET reported = $1 WHERE decision_id ="
        " (SELECT max(decision_id) FROM decisions WHERE request ->> 'payee' = $2)",
        outcome,
        OTHER,
    )
    found = await _get(pool, token_key)
    assert found is not None
    assert found.payees == [SHOP]


@pytest.mark.usefixtures("_on")
@pytest.mark.parametrize(
    ("sql", "target"),
    [
        ("INSERT INTO sanctioned VALUES ($1)", SHOP),
        ("INSERT INTO stops VALUES ('acme', 'payee', $1, 'ada')", SHOP),
        (_REFUSED.format("'search-helper', 'payee', $1"), SHOP),
        (_REFUSED.format("$1, 'agent', 'someone'"), "research-bot"),
    ],
    ids=["sanctioned", "stopped", "a person refused the payee", "a person refused the agent"],
)
async def test_refused_payees_and_agents_are_left_out(
    pool: Pool, token_key: Ed25519PrivateKey, sql: str, target: str
) -> None:
    await _pay_often(pool)
    assert await _get(pool, token_key) is not None
    await pool.execute(sql, target)
    assert await _get(pool, token_key) is None


@pytest.mark.usefixtures("_on")
@pytest.mark.parametrize(
    "stop", [Stop(kind=StopKind.ALL), Stop(kind=StopKind.AGENT, target="research-bot")]
)
async def test_a_stop_ends_it_for_the_agent_and_its_helpers(
    pool: Pool, owner: OwnerActions, token_key: Ed25519PrivateKey, stop: Stop
) -> None:
    await _pay_often(pool)
    await _pay_often(pool, SHOP, "search-helper", "research-bot")
    assert await _get(pool, token_key, HELPER) is not None
    await owner.set_stop(PERSON, stop, on=True)
    assert await _get(pool, token_key) is None
    assert await _get(pool, token_key, HELPER) is None


async def test_the_owners_list_counts_as_known(
    pool: Pool, owner: OwnerActions, token_key: Ed25519PrivateKey
) -> None:
    await _pay_often(pool)
    for only, payees in ((False, [OTHER, SHOP]), (True, [OTHER])):
        listed = f'payees = {{ allowed = ["{OTHER}"], only_allowed = {str(only).lower()},'
        await owner.set_policy(PERSON, WITH_ALLOWANCE.replace("payees = {", listed))
        found = await _get(pool, token_key)
        assert found is not None
        assert found.payees == payees


@pytest.mark.parametrize(
    ("old", "new", "per_payment", "total"),
    [
        ('per_payment = "1.00"', 'per_payment = "0.01"', "10000", "50000"),
        ('above = "0.50"', 'above = "0.005"', "5000", "50000"),
        ('hours = 1, amount = "3.00"', 'hours = 24, amount = "0.04"', "20000", "40000"),
    ],
    ids=["limit for one payment", "a person must approve", "budget nearly used up"],
)
async def test_it_never_goes_past_the_other_limits(
    pool: Pool,
    owner: OwnerActions,
    token_key: Ed25519PrivateKey,
    old: str,
    new: str,
    per_payment: str,
    total: str,
) -> None:
    await _pay_often(pool)
    await owner.set_policy(PERSON, WITH_ALLOWANCE.replace(old, new))
    found = await _get(pool, token_key)
    assert found is not None
    assert (found.per_payment, found.total) == (per_payment, total)


@pytest.mark.usefixtures("_on")
async def test_a_full_allowance_still_fits_into_what_the_signer_reads(
    pool: Pool, owner: OwnerActions, token_key: Ed25519PrivateKey
) -> None:
    many = ", ".join(f'"0x{n:040x}"' for n in range(1, MOST_PAYEES + 20))
    text = WITH_ALLOWANCE.replace("payees = {", f"payees = {{ allowed = [{many}],")
    await owner.set_policy(PERSON, text)
    found = await _get(pool, token_key)
    assert found is not None
    assert len(found.payees) == MOST_PAYEES


@pytest.mark.usefixtures("_on")
async def test_payments_are_recorded_when_we_are_back(
    pool: Pool, checks: Checks, token_key: Ed25519PrivateKey, signer: Signer, link: SignerClient
) -> None:
    await _pay_often(pool)
    text = (await give(pool, token_key, AGENT)).allowance
    assert text is not None
    nonces = [
        signer.sign_from_allowance(text, _order())["authorization"]["nonce"] for _ in range(2)
    ]
    with pytest.raises(Refused, match="allowance_used_up"):
        signer.sign_from_allowance(text, _order())
    before = await read_budget(pool, "acme", "research-bot")
    assert await collect(pool, link, learn=True) == 2
    after = await read_budget(pool, "acme", "research-bot")
    used = [b.left - a.left for b, a in zip(before.lines, after.lines, strict=True)]
    assert used == [Decimal("0.04")] * len(used)

    decision = await checks.get("acme", "research-bot", f"dec_{nonces[0][2:26]}")
    assert (decision.scored_by, decision.risk_score) == (ScoredBy.ALLOWANCE, None)
    assert decision.reasons[0].code == "from_allowance"
    assert await checks.report(AGENT, decision.decision_id, "delivered")
    log = await pool.fetchval("SELECT count(*) FROM events WHERE kind = 'paid_from_allowance'")
    assert log == 2
    assert await collect(pool, link, learn=True) == 0
    assert (await link.look_up("acme", f"tok_{nonces[0][2:26]}")).nonce == nonces[0], (
        "it can be settled"
    )


@pytest.mark.usefixtures("_on")
async def test_nothing_is_lost_or_counted_twice_if_recording_fails(
    pool: Pool,
    token_key: Ed25519PrivateKey,
    signer: Signer,
    link: SignerClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _pay_often(pool)
    text = (await give(pool, token_key, AGENT)).allowance
    assert text is not None
    for _ in range(3):
        signer.sign_from_allowance(text, _order(amount="100"))
    calls = 0

    async def breaks_on_the_second(*args: Any, **more: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ConnectionError("the database went away")
        await log_event(*args, **more)

    with monkeypatch.context() as patch:
        patch.setattr("tillkeeper.service.allowance.log_event", breaks_on_the_second)
        with pytest.raises(ConnectionError):
            await collect(pool, link, learn=False)
    assert await collect(pool, link, learn=False) == 2
    assert await pool.fetchval("SELECT count(*) FROM ledger WHERE state = 'held'") == 3


@pytest.mark.usefixtures("_on")
async def test_the_owner_sees_the_allowance_in_the_worst_case(pool: Pool) -> None:
    budget = await read_budget(pool, "acme", "research-bot")
    assert budget.most_it_could_lose_in_24_hours == Decimal("10.05")


async def test_an_agent_can_get_its_allowance_from_the_api(api: Api) -> None:
    reply = await api.http.get("/v1/allowance", headers=api.agent)
    assert reply.json()["allowance"] is None
    await api.http.put("/v1/policy", json={"text": WITH_ALLOWANCE}, headers=api.person)
    reply = await api.http.get("/v1/allowance", headers=api.agent)
    assert reply.json()["allowance"] is None, "no payee is known yet"
    assert (await api.http.get("/v1/allowance", headers=api.person)).status_code == 401
