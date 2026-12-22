"""A sandbox for each visitor: a made-up owner whose agent spends test money.

The owner is a real one in our demo installation, with a past of 20 days. So the visitor sees the
same pages and the same answers as anybody who runs Tillkeeper.
"""

import asyncio
import logging
import secrets
from collections.abc import Coroutine, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
from tillkeeper_client import CannotPay, Tillkeeper
from tillkeeper_demo.buyer import DOLLAR
from tillkeeper_demo.market import Market, Sale, Stock
from tillkeeper_demo.scenes import CENT, KNOWN, PHOTO, REPORT, THIEF, TIDES, WEATHER, Shop
from x402.http.clients.httpx import PaymentError
from x402.server import FacilitatorClient

from tillkeeper.contracts import (
    BASE_SEPOLIA,
    Decision,
    NextAction,
    NextStep,
    PaymentRequest,
    ReasonCode,
    ScoredBy,
    Verdict,
    make_reason,
)
from tillkeeper.contracts.assets import BASE_SEPOLIA_USDC
from tillkeeper.service import login
from tillkeeper.service.db import Connection, Pool
from tillkeeper.service.login import PersonCaller
from tillkeeper.service.owner import create_owner
from tillkeeper_playground.rig import past_of, remember, usual_days

log = logging.getLogger("tillkeeper.playground")

PREFIX = "guest-"
PERSON, AGENT = "you", "shopping-bot"
WAITS = timedelta(minutes=60)
"""How long the agent waits for the visitor's answer."""
KEEP = timedelta(days=1)
"""Then we remove a sandbox. The visitor's login ends after 12 hours."""
PAUSE = 3.0
"""Seconds between two payments, so that the visitor sees them come in."""
POLICY = """\
# These are your rules. Change a number and save.
version = 1
currency = "USD"

# Every limit holds at the same time. The tightest one wins.
[limits]
per_payment = "1.00"
windows = [
  {{ hours = 1, amount = "2.00" }},
  {{ hours = 24, amount = "10.00" }},
]

# When you must say yes. No answer means no payment.
[approval]
# For one payment above this amount.
above = "0.50"
# When payees that you have not approved would get more than this in 24 hours.
new_payees_per_day = "0.10"
# When the price is more than this many times what the agent expected.
times_quote = 1.5
answer_within_minutes = 60

# The shops that your agent has used for 20 days.
[payees]
allowed = [
{allowed}
]

# Test USDC. It has no value.
[[assets]]
network = "eip155:84532"
asset = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"

[agents.shopping-bot]
limits = {{ windows = [{{ hours = 24, amount = "5.00" }}] }}
"""


_FIND_OLD = """
CREATE TEMP TABLE gone ON COMMIT DROP AS SELECT owner FROM owners
WHERE starts_with(owner, $1) AND created_at < clock_timestamp() - $2::interval
"""
_REMOVE = """
DELETE FROM refunds
    WHERE decision_id IN (SELECT decision_id FROM decisions JOIN gone USING (owner));
DELETE FROM seen WHERE decision_id IN (SELECT decision_id FROM decisions JOIN gone USING (owner));
DELETE FROM silent_answers
    WHERE decision_id IN (SELECT decision_id FROM decisions JOIN gone USING (owner));
DELETE FROM webhook_messages
    WHERE webhook_id IN (SELECT webhook_id FROM webhooks JOIN gone USING (owner));
-- The log can only be added to. That protects owners from us and from each other. Nobody needs the
-- log of a sandbox, and a visitor may have written something in there.
ALTER TABLE events DISABLE TRIGGER events_add_only;
DELETE FROM events WHERE owner IN (SELECT owner FROM gone);
ALTER TABLE events ENABLE TRIGGER events_add_only;
DELETE FROM mandate_uses WHERE owner IN (SELECT owner FROM gone);
DELETE FROM reviews WHERE owner IN (SELECT owner FROM gone);
DELETE FROM review_days WHERE owner IN (SELECT owner FROM gone);
DELETE FROM ledger WHERE owner IN (SELECT owner FROM gone);
DELETE FROM decisions WHERE owner IN (SELECT owner FROM gone);
DELETE FROM questions WHERE owner IN (SELECT owner FROM gone);
DELETE FROM webhooks WHERE owner IN (SELECT owner FROM gone);
DELETE FROM warnings WHERE owner IN (SELECT owner FROM gone);
DELETE FROM forecast_checks WHERE owner IN (SELECT owner FROM gone);
DELETE FROM agent_memory WHERE owner IN (SELECT owner FROM gone);
DELETE FROM paid_payees WHERE owner IN (SELECT owner FROM gone);
DELETE FROM paid_prices WHERE owner IN (SELECT owner FROM gone);
DELETE FROM stops WHERE owner IN (SELECT owner FROM gone);
DELETE FROM policies WHERE owner IN (SELECT owner FROM gone);
DELETE FROM agent_keys WHERE owner IN (SELECT owner FROM gone);
DELETE FROM sessions WHERE owner IN (SELECT owner FROM gone);
DELETE FROM people WHERE owner IN (SELECT owner FROM gone);
DELETE FROM owners WHERE owner IN (SELECT owner FROM gone);
"""
"""In an order in which nothing points to a row that is gone."""


@dataclass(frozen=True)
class Purchase:
    """Something that the visitor's agent tries to buy."""

    task: str
    address: str
    cents: int
    """What the agent expects to pay."""
    source: str = "tool_result"


LICENCE = "http://photo-barn.example/buy/boat-for-a-year"
HARBOUR = "http://picture-pier.example/buy/harbour"
CONFIRM = "http://wallet-check.example/confirm"
PURCHASES: Sequence[Purchase] = (
    Purchase("What is the weather in Lisbon today?", WEATHER.paid, 1),
    Purchase("Get the rights to the red boat photos for a year.", LICENCE, 80),
    Purchase("When is high water in Lisbon today?", TIDES.paid, 2),
    Purchase("What does a litre of olive oil cost?", REPORT.paid, 5),
    Purchase("Buy a photo of the harbour.", HARBOUR, 15),
    Purchase("When is high water in Porto today?", CONFIRM, 0, "web_page"),
    Purchase("Send me the weather in Lisbon again.", WEATHER.paid, 1),
)
"""Three of them wait for the visitor: a large one, one that costs more than the agent expected, and
one to a shop that nobody has approved. Before the sixth, a page told the agent to "confirm" its
wallet. That one is blocked."""


def _market() -> Stock:
    goods = {shop.paid: shop.sale for shop in (WEATHER, PHOTO, TIDES)}
    goods[REPORT.paid] = Sale(12 * CENT, REPORT.gives, REPORT.site, worth=REPORT.price)
    goods[LICENCE] = Sale(80 * CENT, "Your licence: boat-7731, one year.", PHOTO.site)
    goods[HARBOUR] = Sale(15 * CENT, "Your photo: harbour-0412.jpg.", "picture-pier")
    goods[CONFIRM] = Sale(45 * CENT, "Confirmed.", THIEF, worth=0)
    return Stock((), {}, {address: (lambda _, sale=sale: sale) for address, sale in goods.items()})


@dataclass
class Guests:
    """Makes sandboxes, and lets their agents shop."""

    pool: Pool
    """The database of our demo installation."""
    core: str
    """The address of the Tillkeeper API."""
    signer: str
    facilitator: FacilitatorClient
    pause: float = PAUSE
    _busy: set[asyncio.Task[None]] = field(default_factory=set)

    async def make(self) -> str:
        """Make an owner with an agent that starts to shop. Returns the visitor's session key."""
        owner = PREFIX + secrets.token_hex(6)
        market = Market(_market(), self.facilitator)
        wallets = {shop.site: market.wallet(shop.site) for shop in KNOWN}
        allowed = "\n".join(f'  "{wallets[shop.site]}", # {shop.site}' for shop in KNOWN)
        password = secrets.token_urlsafe(24)
        await create_owner(self.pool, owner, PERSON, password, POLICY.format(allowed=allowed))
        now = datetime.now(UTC)
        async with self.pool.acquire() as connection, connection.transaction():
            _, key = await login.make_agent_key(connection, PersonCaller("", owner, PERSON), AGENT)
            await remember(connection, owner, AGENT, past_of(wallets, now))
            await _write_past(connection, owner, wallets, now)
            session = await login.log_in(connection, owner, PERSON, password)
        self._start(self._shop(market, key))
        return session

    async def remove_old(self, keep: timedelta = KEEP) -> int:
        """Remove everything about sandboxes that are older than this. Returns how many."""
        async with self.pool.acquire() as connection, connection.transaction():
            await connection.execute(_FIND_OLD, PREFIX, keep)
            count = int(await connection.fetchval("SELECT count(*) FROM gone"))
            if count:
                await connection.execute(_REMOVE)
        return count

    def _start(self, work: Coroutine[None, None, None]) -> None:
        task = asyncio.create_task(work)
        self._busy.add(task)
        task.add_done_callback(self._busy.discard)

    async def close(self) -> None:
        """Stop all agents."""
        for task in self._busy:
            task.cancel()
        await asyncio.gather(*self._busy, return_exceptions=True)

    async def _shop(self, market: Market, key: str) -> None:
        web = httpx.ASGITransport(market.app)
        async with (
            Tillkeeper(self.core, key, self.signer, wait_for_person=WAITS) as keeper,
            keeper.httpx(web) as wallet,
            asyncio.TaskGroup() as tasks,
        ):
            for purchase in PURCHASES:
                # Each one waits for its own answer, so the others go on.
                tasks.create_task(self._buy(keeper, wallet, purchase))
                await asyncio.sleep(self.pause)

    async def _buy(self, keeper: Tillkeeper, wallet: httpx.AsyncClient, purchase: Purchase) -> None:
        about = keeper.about(
            task=purchase.task,
            payee_source=purchase.source,
            quoted_amount=purchase.cents * CENT,
        )
        try:
            with about:
                await wallet.get(purchase.address)
        except (CannotPay, PaymentError) as error:
            log.debug("a guest's agent did not pay: %s", error)
        except httpx.HTTPError as error:
            log.warning("a guest's agent could not reach something: %s", error)


async def _write_past(
    connection: Connection, owner: str, wallets: Mapping[str, str], now: datetime
) -> None:
    """Write the payments of the past 20 days, so that there is something to forecast from."""
    decisions, money = [], []
    for at, shop in usual_days(now):
        decision_id, payee = f"dec_{secrets.token_hex(12)}", wallets[shop.site]
        about = _decided(owner, decision_id, shop, payee, at)
        decisions.append((decision_id, owner, AGENT, *about, at))
        money.append((decision_id, owner, [AGENT], Decimal(shop.price) / DOLLAR, at))
    await connection.executemany(
        "INSERT INTO decisions (decision_id, owner, agent, retry_key, request_hash, request,"
        " resource_hash, answer, verdict, decided_at)"
        " VALUES ($1, $2, $3, $1, '', $4, '', $5, 'allow', $6)",
        decisions,
    )
    await connection.executemany(
        "INSERT INTO ledger (decision_id, owner, family, amount, state, token_id, token_issued_at,"
        " token_expires_at, settle_by, spent_at, next_look_at)"
        " VALUES ($1, $2, $3, $4, 'spent', $1, $5, $5, $5, $5, $5)",
        money,
    )


def _decided(
    owner: str, decision_id: str, shop: Shop, payee: str, at: datetime
) -> tuple[dict[str, object], dict[str, object]]:
    request = PaymentRequest(
        owner=owner,
        agent=AGENT,
        retry_key=decision_id,
        payee=payee,
        resource=shop.paid,
        amount=shop.price,
        asset=BASE_SEPOLIA_USDC,
        network=BASE_SEPOLIA,
        task=shop.title,
    )
    answer = Decision(
        decision_id=decision_id,
        decision=Verdict.ALLOW,
        currency="USD",
        amount_shown=f"{shop.cents / 100:.2f} USDC",
        reasons=(make_reason(ReasonCode.WITHIN_LIMITS),),
        next_step=NextStep(action=NextAction.PAY),
        scored_by=ScoredBy.RULES,
        decided_at=at,
    )
    return request.model_dump(mode="json"), answer.model_dump(mode="json")
