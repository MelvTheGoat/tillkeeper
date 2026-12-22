"""Check on the blockchain if a seller really sent the money back.

An agent can report a refund. That is only its word. A transfer from the seller's wallet to the
payer's wallet, for at least the same amount and after the payment, is a fact.
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Protocol

import asyncpg
import httpx

from tillkeeper.contracts import PaymentRequest
from tillkeeper.service.db import Pool, log_event
from tillkeeper.service.metrics import ran
from tillkeeper.service.settle import SignerRecords

log = logging.getLogger("tillkeeper")

BETWEEN_LOOKS = timedelta(minutes=5)
LOOK_AGAIN = timedelta(hours=6)
TRIES = 4
LONGEST_AGO = timedelta(days=7)
"""We do not search for refunds of older payments. The search would take too many questions."""

_SAID = """
SELECT d.decision_id, d.owner, d.request, l.token_id, l.token_issued_at
FROM decisions d JOIN ledger l USING (decision_id) LEFT JOIN refunds r USING (decision_id)
WHERE d.reported = 'refunded' AND l.state = 'spent'
    AND d.decided_at > $1::timestamptz - $2::interval
    AND (r.decision_id IS NULL
         OR (r.transfer IS NULL AND r.tries < $4 AND r.looked_at < $1::timestamptz - $3::interval))
ORDER BY d.decided_at LIMIT 100
"""


class Transfers(Protocol):
    """Where to look for money that moved."""

    async def find_transfers(
        self,
        *,
        network: str,
        asset: str,
        sender: str,
        receiver: str,
        least: int,
        since: datetime,
    ) -> list[str]:
        """Return an ID for each transfer of at least this much since then, oldest first."""


async def keep_checking(pool: Pool, signer: SignerRecords, chain: Transfers) -> None:
    """Check refunds that agents reported, again and again."""
    while True:
        try:
            await check_refunds(pool, signer, chain)
            ran("refunds")
        except Exception:
            log.exception("could not look for refunds, trying again later")
        await asyncio.sleep(BETWEEN_LOOKS.total_seconds())


async def check_refunds(
    pool: Pool, signer: SignerRecords, chain: Transfers, *, now: datetime | None = None
) -> int:
    """Look for every refund that an agent reported. Returns how many we found."""
    now = now or await pool.fetchval("SELECT clock_timestamp()")
    rows = await pool.fetch(_SAID, now, LONGEST_AGO, LOOK_AGAIN, TRIES)
    return sum([await _check(pool, signer, chain, row, now) for row in rows])


async def _check(
    pool: Pool, signer: SignerRecords, chain: Transfers, row: asyncpg.Record, now: datetime
) -> bool:
    request = PaymentRequest.model_validate(row["request"])
    try:
        signed = await signer.look_up(row["owner"], row["token_id"])
        if signed is None or signed.payer is None:
            return False
        found = await chain.find_transfers(
            network=request.network,
            asset=request.asset,
            sender=request.payee,
            receiver=signed.payer,
            least=request.amount,
            since=row["token_issued_at"],
        )
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        log.warning("no refund check for %s: %s", row["decision_id"], type(error).__name__)
        return False
    async with pool.acquire() as connection, connection.transaction():
        # The same transfer cannot be the refund of two payments.
        taken = await connection.fetch(
            "SELECT transfer FROM refunds WHERE transfer = ANY ($1)", found
        )
        free = [one for one in found if one not in {r["transfer"] for r in taken}]
        transfer = free[0] if free else None
        await connection.execute(
            "INSERT INTO refunds (decision_id, transfer, looked_at, tries)"
            " VALUES ($1, $2, $3, 1) ON CONFLICT (decision_id) DO UPDATE SET"
            " transfer = excluded.transfer, looked_at = excluded.looked_at,"
            " tries = refunds.tries + 1",
            row["decision_id"],
            transfer,
            now,
        )
        if transfer is None:
            return False
        await log_event(
            connection,
            at=now,
            owner=row["owner"],
            kind="refund_seen",
            actor="settler",
            decision_id=row["decision_id"],
            data={"transfer": transfer},
        )
    return True
