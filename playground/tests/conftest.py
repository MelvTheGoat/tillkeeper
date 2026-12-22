"""A whole demo installation inside the test: database, service, signer and playground."""

import asyncio
import secrets
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager, closing
from dataclasses import dataclass
from pathlib import Path

import asyncpg
import httpx
import pytest
import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from eth_account import Account
from redis.asyncio import Redis
from starlette.applications import Starlette
from tillkeeper_playground.app import Limits, Playground, Settings
from tillkeeper_playground.app import make_app as make_playground
from tillkeeper_playground.rig import Rig
from tillkeeper_signer.app import make_app as make_signer_app
from tillkeeper_signer.signer import Signer, UsedTokens

from playground.tests.fakes import DATABASE, REDIS, Nods, Script
from tillkeeper.service.api import make_app
from tillkeeper.service.config import Settings as CoreSettings
from tillkeeper.service.db import connect, migrate


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@asynccontextmanager
async def served(app: Starlette) -> AsyncIterator[str]:
    """Serve an app on a free port. Returns its address."""
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
    running = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    await running


@dataclass(frozen=True)
class Demo:
    """The running installation."""

    core: httpx.AsyncClient
    """The Tillkeeper API."""
    website: httpx.AsyncClient
    """Talks to the playground, like the website does."""
    playground: Playground
    script: Script
    """Plays the AI model."""


@pytest.fixture
async def demo(tmp_path: Path) -> AsyncIterator[Demo]:
    name = f"playground_{secrets.token_hex(6)}"
    admin = await asyncpg.connect(f"{DATABASE}/postgres")
    await admin.execute(f"CREATE DATABASE {name}")
    url = f"{DATABASE}/{name}"
    pool = await connect(url, size=1)
    await migrate(pool)
    await pool.close()
    token_key, script = Ed25519PrivateKey.generate(), Script()
    async with AsyncExitStack() as stack:
        used = stack.enter_context(closing(UsedTokens(str(tmp_path / "tokens.db"))))
        signer = Signer(Account.create(), token_key.public_key(), used)
        core = await stack.enter_async_context(
            served(make_app(CoreSettings(url, REDIS, token_key)))
        )
        sign = await stack.enter_async_context(served(make_signer_app(signer, "unused")))
        settings = Settings(url, REDIS, core, sign, "http://nobody.invalid")
        app = make_playground(settings, script)
        await stack.enter_async_context(app.router.lifespan_context(app))
        playground: Playground = app.state.playground
        playground.guests.facilitator = Nods()
        playground.guests.pause = 0
        playground.rig = Rig(DATABASE, REDIS, Nods())
        yield Demo(
            await stack.enter_async_context(httpx.AsyncClient(base_url=core)),
            await stack.enter_async_context(
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app),
                    base_url="http://playground",
                    # Tests that run at the same time must not count each other's visits.
                    headers={"X-Visitor": secrets.token_hex(8)},
                )
            ),
            playground,
            script,
        )
    await admin.execute(f"DROP DATABASE {name} WITH (FORCE)")
    await admin.close()


@pytest.fixture
async def limits() -> AsyncIterator[Limits]:
    redis: Redis = Redis.from_url(REDIS)
    yield Limits(redis)
    await redis.aclose()
