"""How the service uses its database connections."""

import re
from importlib.resources import files

import pytest

from tillkeeper.service.checks import FIND_RETRY
from tillkeeper.service.db import Pool

LASTING = re.compile(
    r"\bLISTEN\b|\"SET (?!LOCAL|TRANSACTION)|set_config\(|pg_(try_)?advisory_lock|WITH HOLD"
    r"|TEMP(ORARY)? TABLE|add_(log_|query_logger|listener)"
)
"""What stays on a connection after its transaction ended."""


@pytest.mark.parametrize(
    "code",
    ['"SET ROLE ada"', '"SET timezone = 1"', '"LISTEN news"', '"SELECT pg_advisory_lock(1)"'],
)
def test_we_know_what_stays_on_a_connection(code: str) -> None:
    assert LASTING.search(f"await connection.execute({code})")


def test_nothing_stays_on_a_connection() -> None:
    """The pool does not clean connections, so that a check is faster. Nothing may need it."""
    for file in files("tillkeeper.service").iterdir():
        if file.name.endswith(".py"):
            assert not LASTING.search(file.read_text()), file.name


@pytest.mark.anyio
async def test_a_failed_transaction_leaves_nothing_behind(pool: Pool) -> None:
    async with pool.acquire() as connection:
        await connection.execute("BEGIN")
    async with pool.acquire() as connection:
        assert not connection.is_in_transaction()


@pytest.mark.anyio
async def test_a_retry_is_found_by_its_key(pool: Pool) -> None:
    """With an index on the owner, Postgres would read every answer that a new owner ever got."""
    async with pool.acquire() as connection, connection.transaction():
        await connection.execute("SET LOCAL enable_seqscan = off")
        plan = await connection.fetch(f"EXPLAIN {FIND_RETRY}", "acme", "research-bot", "retry-1")
    text = "\n".join(row[0] for row in plan)
    assert "Index Scan using decisions_retry" in text
    assert "Index Cond: ((retry_key = 'retry-1'::text) AND (agent = 'research-bot'::text))" in text
