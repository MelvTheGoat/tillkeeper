"""A fresh database for each test, and a service that runs in the same process."""

import asyncio
import os
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

import asyncpg
import httpx
import pytest
import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from redis.asyncio import Redis

from tillkeeper.contracts import BASE_SEPOLIA, PaymentRequest
from tillkeeper.contracts.assets import BASE_SEPOLIA_USDC
from tillkeeper.risk.model import load_model
from tillkeeper.service.accounts import create_owner
from tillkeeper.service.api import make_app
from tillkeeper.service.checks import Checks
from tillkeeper.service.config import Settings
from tillkeeper.service.db import Pool, connect, let_use, migrate
from tillkeeper.service.limits import RateLimits
from tillkeeper.service.login import AgentCaller, PersonCaller
from tillkeeper.service.owner import OwnerActions

DATABASE = os.environ.get(
    "TILLKEEPER_TEST_DATABASE_URL", "postgresql://postgres:local@127.0.0.1:25432"
)
# The test database has no TLS. If a test ends while a new connection asks for it, asyncpg raises an
# error that nobody can catch.
os.environ.setdefault("PGSSLMODE", "disable")
REDIS = os.environ.get("TILLKEEPER_TEST_REDIS_URL", "redis://127.0.0.1:26379")
PASSWORD = "a long test password"  # noqa: S105 - used only in tests
POLICY = """
version = 1
currency = "USD"
limits = { per_payment = "1.00", windows = [{ hours = 24, amount = "10.00" }] }
approval = { above = "0.50" }
payees = { blocked = ["0x000000000000000000000000000000000000dEaD"] }
assets = [{ network = "eip155:84532", asset = "0x036CbD53842c5426634e7929541eC2318f3dCF7e" }]
# One bad payment may cost all of the budget, so that a question is worth it even here.
costs = { follow_up_share = 1 }
[agents.research-bot]
limits = { windows = [{ hours = 1, amount = "3.00" }] }
[agents.search-helper]
parent = "research-bot"
"""
AGENT = AgentCaller("", "acme", "research-bot")
HELPER = AgentCaller("", "acme", "search-helper")
PERSON = PersonCaller("", "acme", "ada")


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    """Run async tests on asyncio."""
    return "asyncio"


@dataclass(frozen=True)
class Template:
    """A database to copy, and the user that the service runs as. The user has few rights."""

    name: str
    user: str
    password: str

    def url(self, database: str) -> str:
        """Return where to find a copy, for the service."""
        server = urlsplit(DATABASE)
        return (
            f"postgresql://{self.user}:{self.password}@{server.hostname}:{server.port}/{database}"
        )


@pytest.fixture(scope="session")
async def template() -> AsyncIterator[Template]:
    """Make one database with all tables, to copy for each test."""
    name = f"template_{secrets.token_hex(6)}"
    service = Template(name, f"service_{secrets.token_hex(6)}", secrets.token_hex(16))
    admin = await asyncpg.connect(f"{DATABASE}/postgres")
    await admin.execute(f"CREATE DATABASE {name}")
    await admin.execute(f"CREATE USER {service.user} PASSWORD '{service.password}'")
    pool = await connect(f"{DATABASE}/{name}", size=1)
    await migrate(pool)
    await let_use(pool, service.user)
    await create_owner(pool, "acme", "ada", PASSWORD, POLICY)
    await pool.close()
    yield service
    await admin.execute(f"DROP DATABASE {name}")
    await admin.execute(f"DROP USER {service.user}")
    await admin.close()


@pytest.fixture
async def database(template: Template) -> AsyncIterator[str]:
    """Copy the ready-made database for one test."""
    name = f"test_{secrets.token_hex(6)}"
    admin = await asyncpg.connect(f"{DATABASE}/postgres")
    await admin.execute(f"CREATE DATABASE {name} TEMPLATE {template.name}")
    yield template.url(name)
    await admin.execute(f"DROP DATABASE {name} WITH (FORCE)")
    await admin.close()


@pytest.fixture
async def pool(database: str) -> AsyncIterator[Pool]:
    """Connect to this test's database."""
    pool = await connect(database, size=20)
    yield pool
    await pool.close()


@pytest.fixture
async def tables_owner(database: str) -> AsyncIterator[Pool]:
    """Connect to this test's database as the user who made the tables, and may do anything."""
    pool = await connect(f"{DATABASE}/{database.rpartition('/')[2]}", size=1)
    yield pool
    await pool.close()


@pytest.fixture
def token_key() -> Ed25519PrivateKey:
    """Make a key for approval tokens."""
    return Ed25519PrivateKey.generate()


@pytest.fixture
def checks(pool: Pool, token_key: Ed25519PrivateKey) -> Checks:
    """Return the check itself, without the API."""
    return Checks(pool, token_key)


@pytest.fixture
def model_checks(pool: Pool, token_key: Ed25519PrivateKey) -> Checks:
    """Return the check with the risk model that we ship."""
    return Checks(pool, token_key, load_model())


@pytest.fixture
def owner(pool: Pool) -> OwnerActions:
    """Return what a person can do."""
    return OwnerActions(pool)


@pytest.fixture
def pay(payment: dict[str, Any]) -> Callable[..., PaymentRequest]:
    """Build payment requests. Each has a new retry key unless you give one."""

    def build(dollars: float = 0.01, **changes: Any) -> PaymentRequest:
        base = payment | {
            "amount": str(round(dollars * 1_000_000)),
            "retry_key": secrets.token_hex(8),
        }
        return PaymentRequest.model_validate(base | changes)

    return build


SHOP = "0x" + "ab" * 20
USDC = BASE_SEPOLIA_USDC


async def spent(pool: Pool, days_ago: float, amount: float, *names: str, payee: str = SHOP) -> None:
    """Write a payment from the past into the database."""
    at, name = datetime.now(UTC) - timedelta(days=days_ago), secrets.token_hex(12)
    family = names or ("research-bot",)
    async with pool.acquire() as connection, connection.transaction():
        await connection.execute(
            "INSERT INTO decisions VALUES"
            " ($1, 'acme', $2, $1, '', $3, '', '{}'::jsonb, 'allow', $4)",
            *(name, family[0], {"payee": payee, "network": BASE_SEPOLIA, "asset": USDC}, at),
        )
        await connection.execute(
            "INSERT INTO ledger VALUES ($1, 'acme', $2, $3, 'spent', $1, $4, $4, $4, $4, $4)",
            *(name, list(family), Decimal(str(amount)), at),
        )


type TimeMachine = Callable[[timedelta], Awaitable[None]]


@pytest.fixture
def time_passes(pool: Pool) -> TimeMachine:
    """Make everything in the database older, which is the same as moving the clock forward."""

    columns = {
        "ledger": ["token_issued_at", "token_expires_at", "settle_by", "spent_at", "next_look_at"],
        "decisions": ["decided_at", "answer_by"],
        "sessions": ["expires_at"],
        "questions": ["opened_at", "until"],
        "webhook_messages": ["at", "next_try_at"],
    }

    async def move(by: timedelta) -> None:
        for table, names in columns.items():
            changes = ", ".join(f"{name} = {name} - $1::interval" for name in names)
            await pool.execute(f"UPDATE {table} SET {changes}", by)  # noqa: S608 - fixed names

    return move


@dataclass(frozen=True)
class Api:
    """The running API and a login for a person and an agent."""

    app: FastAPI
    http: httpx.AsyncClient
    person: dict[str, str]
    agent: dict[str, str]


@pytest.fixture
async def api(database: str, token_key: Ed25519PrivateKey) -> AsyncIterator[Api]:
    """Run the whole API inside the test."""
    settings = Settings(database, REDIS, token_key, webhook_key=b"k" * 32, checks_per_second=1000)
    app = make_app(settings)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as http,
    ):
        # Tests that run at the same time must not count each other's requests, and a new second or
        # minute must not start in the middle of a test.
        redis: Redis = Redis.from_url(REDIS)
        limits = RateLimits(redis, 20, prefix=secrets.token_hex(8), clock=lambda: 0)
        app.state.service = replace(app.state.service, limits=limits)
        login = {"owner": "acme", "name": "ada", "password": PASSWORD}
        session = (await http.post("/v1/login", json=login)).json()["session_key"]
        person = {"Authorization": f"Bearer {session}"}
        made = await http.post("/v1/keys", json={"agent": "research-bot"}, headers=person)
        yield Api(app, http, person, {"Authorization": f"Bearer {made.json()['key']}"})
        await redis.aclose()


@pytest.fixture
async def env(api: Api) -> AsyncIterator[dict[str, str]]:
    """Serve the API on a real port. Returns the settings an agent needs to reach it."""
    config = uvicorn.Config(api.app, port=0, lifespan="off", log_level="error")
    server = uvicorn.Server(config)
    running = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield {
        "PATH": os.environ["PATH"],
        "TILLKEEPER_URL": f"http://127.0.0.1:{port}",
        "TILLKEEPER_KEY": api.agent["Authorization"].removeprefix("Bearer "),
    }
    server.should_exit = True
    await running
