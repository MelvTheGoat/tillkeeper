"""Owners and people: added, changed and removed by whoever runs Tillkeeper."""

import asyncio
import os
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.service.conftest import PASSWORD, POLICY, REDIS, Api, TimeMachine
from tillkeeper.service.db import Pool

pytestmark = pytest.mark.anyio
NEW = "another long password"


@pytest.fixture
def run(tables_owner: Pool, database: str, tmp_path: Path) -> Any:
    """Return a function that runs a command as the user who owns the tables."""
    del tables_owner  # Its fixture proves that this user can reach the database.
    token = tmp_path / "token.key"
    token.write_text("QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUE=")
    server = os.environ.get(
        "TILLKEEPER_TEST_DATABASE_URL", "postgresql://postgres:local@127.0.0.1:25432"
    )
    env = os.environ | {
        "TILLKEEPER_DATABASE_URL": f"{server}/{database.rpartition('/')[2]}",
        "TILLKEEPER_REDIS_URL": REDIS,
        "TILLKEEPER_TOKEN_KEY_FILE": str(token),
    }

    async def command(*words: str, stdin: str = "") -> tuple[int | None, str]:
        process = await asyncio.create_subprocess_exec(
            *("python", "-m", "tillkeeper.service", *words),
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, error = await asyncio.wait_for(process.communicate(stdin.encode()), 60)
        text = (out + error).decode()
        assert "Traceback" not in text, text
        return process.returncode, text

    return command


async def can_log_in(api: Api, owner: str, name: str, password: str) -> bool:
    login = {"owner": owner, "name": name, "password": password}
    return (await api.http.post("/v1/login", json=login)).status_code == 200


async def test_a_new_password_ends_every_session(api: Api, run: Any) -> None:
    code, _ = await run("set-password", "acme", "ada", stdin=NEW + "\n")
    assert code == 0
    assert (await api.http.get("/v1/policy", headers=api.person)).status_code == 401
    assert not await can_log_in(api, "acme", "ada", PASSWORD)
    assert await can_log_in(api, "acme", "ada", NEW)


async def test_people_come_and_go(api: Api, run: Any, pool: Pool) -> None:
    code, says = await run("remove-person", "acme", "ada")
    assert (code, "last person" in says) == (1, True)
    assert (await run("add-person", "acme", "bob", stdin=NEW))[0] == 0
    assert await can_log_in(api, "acme", "bob", NEW)
    assert (await run("remove-person", "acme", "ada"))[0] == 0
    assert (await api.http.get("/v1/policy", headers=api.person)).status_code == 401
    assert not await can_log_in(api, "acme", "ada", PASSWORD)
    # The agents go on.
    assert (await api.http.get("/v1/budget", headers=api.agent)).status_code == 200
    log = await pool.fetch("SELECT kind, data FROM events WHERE actor = 'operator' ORDER BY at")
    assert [(row["kind"], row["data"]) for row in log] == [
        ("person_added", {"name": "bob"}),
        ("person_removed", {"name": "ada"}),
    ]


async def test_an_owner_can_be_removed_with_everything(api: Api, run: Any, pool: Pool) -> None:
    assert (await run("create-owner", "beta", "eve", "-", stdin=f"{NEW}\n{POLICY}"))[0] == 0
    before = await pool.fetchval("SELECT count(*) FROM events WHERE owner = 'acme'")
    code, says = await run("remove-owner", "beta")
    assert (code, "--yes" in says) == (1, True)
    assert await can_log_in(api, "beta", "eve", NEW)
    assert (await run("remove-owner", "beta", "--yes"))[0] == 0
    tables = await pool.fetch(
        "SELECT table_name FROM information_schema.columns"
        " WHERE table_schema = 'public' AND column_name = 'owner'"
    )
    assert len(tables) > 15
    for (table,) in tables:
        left = await pool.fetchval(f"SELECT count(*) FROM {table} WHERE owner = 'beta'")  # noqa: S608
        assert left == 0, table
    assert await pool.fetchval("SELECT count(*) FROM events WHERE owner = 'acme'") == before


@pytest.mark.parametrize(
    ("words", "stdin", "says"),
    [
        (("create-owner", "beta", "eve", "-"), "short\n" + POLICY, "at least 12"),
        (("create-owner", "beta", "eve", "-"), "x" * 300 + "\n" + POLICY, "at most 256"),
        (("create-owner", "acme", "eve", "-"), f"{NEW}\n{POLICY}", "already an owner"),
        (("create-owner", "beta shop", "eve", "-"), f"{NEW}\n{POLICY}", "use letters"),
        (("create-owner", "beta", "eve", "-"), f"{NEW}\nversion = 7", "version"),
        (("create-owner", "beta", "eve", "/no/such.toml"), NEW, "no file"),
        (("add-person", "nobody", "eve"), NEW, "no owner"),
        (("add-person", "acme", "ada"), NEW, "already"),
        (("set-password", "acme", "eve"), NEW, "nobody with this name"),
        (("remove-owner", "nobody", "--yes"), "", "no owner"),
        (("create-key", "acme", "ada", "not a name"), "", "agent: use letters"),
        (("create-key", "nobody", "ada", "research-bot"), "", "owner: Nothing has this ID"),
    ],
)
async def test_a_mistake_is_explained_in_words(
    run: Any, pool: Pool, words: tuple[str, ...], stdin: str, says: str
) -> None:
    code, said = await run(*words, stdin=stdin)
    assert (code, says in said) == (1, True), said
    assert await pool.fetchval("SELECT count(*) FROM owners") == 1


async def test_old_sessions_are_removed(api: Api, time_passes: TimeMachine, pool: Pool) -> None:
    await time_passes(timedelta(hours=13))
    assert await can_log_in(api, "acme", "ada", PASSWORD)
    assert await pool.fetchval("SELECT count(*) FROM sessions") == 1
