"""What the model saw is kept, and matched with what became of the payment."""

from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from tests.service.conftest import AGENT
from tillkeeper.contracts import PaymentRequest
from tillkeeper.risk.features import NAMES
from tillkeeper.risk.model import load_model
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.lessons import FEATURES_ID, pack, unpack

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]
EVER = datetime(2026, 1, 1, tzinfo=UTC)
WALLET = "0x" + "1" * 40


async def test_the_saved_numbers_give_exactly_the_live_score(
    model_checks: Checks, pay: Pay, pool: Pool
) -> None:
    for task in (None, "Buy a report"):
        for _ in range(3):
            decision = await model_checks.check(AGENT, pay(0.02, task=task))
            row = await pool.fetchrow(
                "SELECT * FROM seen WHERE decision_id = $1", decision.decision_id
            )
            assert row is not None
            assert row["features"] == FEATURES_ID
            assert row["model"] == load_model().version
            numbers = unpack(row["numbers"])
            assert [len(some) for some in numbers] == [len(NAMES)] * 2
            assert load_model().chance_of(numbers) == row["chance"]
            assert round(row["chance"], 6) == decision.risk_score
            assert (row["amount"], row["could_lose"] <= 10) == (0.02, True)


async def test_nothing_is_kept_for_a_dry_run_or_without_a_model(
    checks: Checks, model_checks: Checks, pay: Pay, pool: Pool
) -> None:
    await model_checks.preview(AGENT, pay())
    await checks.check(AGENT, pay())
    assert await pool.fetchval("SELECT count(*) FROM seen") == 0


def test_packing_loses_nothing() -> None:
    rows = [[0.1 * n for n in range(len(NAMES))], [float("inf")] * len(NAMES)]
    assert unpack(pack(rows)) == tuple(rows)
