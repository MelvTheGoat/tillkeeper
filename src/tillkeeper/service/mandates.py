"""Check the signed mandate of a payment, and remember what was paid with it.

A mandate can have a budget, or allow one payment a month. AP2 leaves it to whoever checks the
mandate to keep count. We count money from the moment that it is set aside, until we know that the
payment can never happen.
"""

from datetime import UTC, datetime
from decimal import Decimal

from tillkeeper.adapters.ap2 import DoesNotFit, Mandate, NotValid, Used, check_mandate, used_up
from tillkeeper.contracts import PaymentRequest, Policy, ReasonCode
from tillkeeper.service.db import Connection

type Found = tuple[Mandate | None, ReasonCode | None]
"""The mandate, if it is good, or what is wrong."""


async def look(
    connection: Connection, request: PaymentRequest, policy: Policy, now: datetime
) -> Found:
    """Check the mandate of a payment, if it has one."""
    if request.mandate is None:
        return None, ReasonCode.MANDATE_MISSING if policy.mandates.required else None
    try:
        mandate = check_mandate(request.mandate, policy.mandates.keys, request, now)
    except NotValid:
        return None, ReasonCode.MANDATE_INVALID
    except DoesNotFit:
        return None, ReasonCode.MANDATE_MISMATCH
    rows = await connection.fetch(
        "SELECT fingerprint, sum(u.amount) AS amount, count(*) AS times, max(used_at) AS last"
        " FROM mandate_uses u JOIN ledger l USING (decision_id)"
        " WHERE u.owner = $1 AND fingerprint = ANY ($2) AND l.state <> 'released'"
        " GROUP BY fingerprint",
        request.owner,
        list(mandate.fingerprints),
    )
    used = {
        row["fingerprint"]: Used(
            Decimal(row["amount"]), row["times"], row["last"].astimezone(UTC).date()
        )
        for row in rows
    }
    if used_up(mandate, used, now.astimezone(UTC).date()):
        return None, ReasonCode.MANDATE_USED_UP
    return mandate, None


async def remember(
    connection: Connection, owner: str, decision_id: str, mandate: Mandate, now: datetime
) -> None:
    """Note that this payment uses the mandate."""
    await connection.executemany(
        "INSERT INTO mandate_uses VALUES ($1, $2, $3, $4, $5)",
        [(owner, one, decision_id, mandate.amount, now) for one in mandate.fingerprints],
    )
