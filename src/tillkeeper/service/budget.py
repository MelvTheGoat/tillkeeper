"""Rolling budgets that hold when many payments arrive at once.

Every function here must run in a transaction that holds the owner's lock. See `lock_owner`.

Why the limits hold: at the moment a payment is let through, everything that may still be paid is
counted, however old it is, plus everything spent inside the window. So for any stretch of time as
long as the window, the last payment let through in it was checked against all the others.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal

from tillkeeper.contracts import BudgetLeft, ErrorCode, Policy, TillkeeperError
from tillkeeper.contracts.policy import Limits
from tillkeeper.service.db import Connection

type AppliesTo = Literal["owner", "agent", "parent_agent"]
DAY = timedelta(hours=24)


@dataclass(frozen=True)
class Line:
    """One rolling limit and how much of it is used."""

    applies_to: AppliesTo
    agent: str | None
    """Whose spending counts. Empty means the whole owner."""
    window: timedelta
    limit: Decimal
    used: Decimal
    still_counts_tomorrow: Decimal
    """Money already spent that will still be inside the window in 24 hours."""

    @property
    def left(self) -> Decimal:
        """What can still be spent now. Never below zero, even after a limit is lowered."""
        return max(Decimal(0), self.limit - self.used)

    @property
    def most_in_a_day(self) -> Decimal:
        """The most this limit would let through in the next 24 hours.

        Money that is set aside counts as money that could be lost.
        """
        if self.window < DAY:
            return self.limit * -(-DAY // self.window)
        return max(Decimal(0), self.limit - self.still_counts_tomorrow)

    def after(self, amount: Decimal) -> "Line":
        """Return the line as it will be once this much more is set aside."""
        return replace(self, used=self.used + amount)

    def show(self) -> BudgetLeft:
        """Write it for a decision."""
        hours = int(self.window.total_seconds() // 3600)
        return BudgetLeft(
            applies_to=self.applies_to,
            window_hours=hours,
            limit=self.limit,
            left=_without_zeros(self.left),
        )


@dataclass(frozen=True)
class NewPayee:
    """What we know about a payee that no person has approved."""

    limit: Decimal
    """How much may go to all such payees together in 24 hours."""
    used: Decimal
    refused: bool = False
    """A person said no to it in the last 24 hours."""


def _without_zeros(amount: Decimal) -> Decimal:
    """Write 2.500000 as 2.5, but keep 100 as 100."""
    whole = amount.to_integral_value()
    return whole if whole == amount else amount.normalize()


def levels(policy: Policy, agent: str) -> list[tuple[AppliesTo, str | None, Limits]]:
    """List every set of limits that a payment by this agent must fit."""
    found: list[tuple[AppliesTo, str | None, Limits]] = []
    for depth, name in enumerate(policy.family(agent)):
        own = policy.agents.get(name)
        if own is not None:
            found.append(("agent" if depth == 0 else "parent_agent", name, own.limits))
    found.append(("owner", None, policy.limits))
    return found


async def lock_owner(connection: Connection, owner: str) -> datetime:
    """Let one budget change at a time happen for this owner, and return the time.

    The time comes from the database, so all servers agree on it. The inner query waits for the
    lock, and only then does the outer one read the clock.
    """
    now: datetime | None = await connection.fetchval(
        "SELECT clock_timestamp() FROM"
        " (SELECT 1 FROM owners WHERE owner = $1 FOR NO KEY UPDATE) AS locked",
        owner,
    )
    if now is None:
        raise TillkeeperError(ErrorCode.NOT_FOUND)
    return now


async def read_lines(
    connection: Connection, owner: str, agent: str, policy: Policy, now: datetime
) -> list[Line]:
    """Work out how much of each limit is used."""
    wanted = [
        (applies_to, name, timedelta(hours=w.hours), w.amount)
        for applies_to, name, limits in levels(policy, agent)
        for w in limits.windows
    ]
    rows = await connection.fetch(
        """
        SELECT coalesce(sum(l.amount), 0) AS used,
               coalesce(sum(l.amount) FILTER (WHERE l.spent_at > w.since + interval '24 hours'), 0)
                   AS still_counts_tomorrow
        FROM unnest($2::text[], $3::timestamptz[]) WITH ORDINALITY AS w (agent, since, place)
        LEFT JOIN ledger l ON l.owner = $1
            AND (l.state = 'held' OR (l.state = 'spent' AND l.spent_at > w.since))
            AND (w.agent IS NULL OR w.agent = ANY (l.family))
        GROUP BY w.place ORDER BY w.place
        """,
        owner,
        [name for _, name, _, _ in wanted],
        [now - window for _, _, window, _ in wanted],
    )
    return [
        Line(applies_to, name, window, limit, row["used"], row["still_counts_tomorrow"])
        for (applies_to, name, window, limit), row in zip(wanted, rows, strict=True)
    ]


async def read_new_payee(
    connection: Connection, owner: str, payee: str, amount: Decimal, policy: Policy, now: datetime
) -> NewPayee | None:
    """See if this payee is new to the owner, and what went to new payees in the last 24 hours.

    Returns nothing if the owner has no limit for them, or if the payee is approved for this amount.
    """
    limit = policy.approval.new_payees_per_day
    if limit is None or payee in policy.payees.allowed:
        return None
    row = await connection.fetchrow(
        """
        SELECT (SELECT coalesce(sum(amount), 0) FROM ledger WHERE owner = $1 AND new_payee
                    AND (state = 'held' OR (state = 'spent' AND spent_at > $4))) AS used,
               max(until) FILTER (WHERE state = 'approved' AND amount >= $3) AS yes,
               max(until) FILTER (WHERE state = 'refused') AS no
        FROM questions WHERE owner = $1 AND payee = $2 AND covers = 'new_payee'
        """,
        owner,
        payee,
        float(amount),
        now - DAY,
    )
    yes, no = (row["yes"], row["no"]) if row else (None, None)
    if yes is not None and (no is None or yes > no):  # The last answer counts.
        return None
    return NewPayee(limit, row["used"] if row else Decimal(0), no is not None and no > now)


def most_it_could_lose(lines: Sequence[Line]) -> Decimal:
    """Return the most a fully hijacked agent could spend in the next 24 hours."""
    return min(line.most_in_a_day for line in lines)


async def reserve(
    connection: Connection,
    *,
    decision_id: str,
    owner: str,
    family: Sequence[str],
    amount: Decimal,
    token_id: str,
    token_issued_at: datetime,
    token_expires_at: datetime,
    settle_by: datetime,
    new_payee: bool = False,
) -> None:
    """Set money aside before anything is signed."""
    await connection.execute(
        "INSERT INTO ledger (decision_id, owner, family, amount, state, token_id,"
        " token_issued_at, token_expires_at, settle_by, next_look_at, new_payee)"
        " VALUES ($1, $2, $3, $4, 'held', $5, $6, $7, $8, $7, $9)",
        decision_id,
        owner,
        list(family),
        amount,
        token_id,
        token_issued_at,
        token_expires_at,
        settle_by,
        new_payee,
    )


async def mark_spent(connection: Connection, decision_id: str) -> bool:
    """The payment went through, or we must assume so. Count it from the last possible moment.

    Returns False if this was already settled.
    """
    done = await connection.execute(
        "UPDATE ledger SET state = 'spent', spent_at = settle_by"
        " WHERE decision_id = $1 AND state = 'held'",
        decision_id,
    )
    return done == "UPDATE 1"


async def release(connection: Connection, decision_id: str) -> bool:
    """Give the money back. Only for a payment that can never happen."""
    done = await connection.execute(
        "UPDATE ledger SET state = 'released' WHERE decision_id = $1 AND state = 'held'",
        decision_id,
    )
    return done == "UPDATE 1"
