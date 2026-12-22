"""What a person sees about their agents: who they are, and what they paid lately."""

from enum import StrEnum
from typing import Any

from tillkeeper.contracts import Decision
from tillkeeper.contracts.types import Contract, Name, Time
from tillkeeper.service.db import Pool


class KeyView(Contract):
    """A key that works. The key itself is never shown again."""

    key_id: str
    made_by: str
    made_at: Time


class AgentView(Contract):
    """One agent of the owner."""

    agent: Name
    keys: tuple[KeyView, ...]
    """Empty if its key was revoked."""


class MoneyState(StrEnum):
    """What became of the money of a payment that we allowed."""

    HELD = "held"
    """Set aside. The agent may still pay with it."""
    SPENT = "spent"
    RELEASED = "released"
    """The payment was never made, so the budget has the money back."""


class PastDecision(Contract):
    """One answer, with what the agent asked for."""

    decision: Decision
    agent: Name
    request: dict[str, Any]
    """The task, the payee and the rest of what the agent asked for. Secrets are hidden."""
    money: MoneyState | None
    """Empty if we did not allow the payment."""


_AGENTS = """
SELECT agent, coalesce(
    jsonb_agg(
        jsonb_build_object('key_id', key_id, 'made_by', created_by, 'made_at', created_at)
        ORDER BY created_at
    ) FILTER (WHERE revoked_at IS NULL),
    '[]'
) AS keys
FROM agent_keys WHERE owner = $1 GROUP BY agent ORDER BY agent
"""
_NEWEST = """
SELECT d.answer AS decision, d.agent, d.request - 'mandate' AS request, l.state AS money
FROM decisions d LEFT JOIN ledger l USING (decision_id)
WHERE d.owner = $1 ORDER BY d.decided_at DESC LIMIT $2
"""


async def list_agents(pool: Pool, owner: str) -> list[AgentView]:
    """List every agent that ever had a key."""
    return [AgentView.model_validate(dict(row)) for row in await pool.fetch(_AGENTS, owner)]


async def newest_decisions(pool: Pool, owner: str, limit: int) -> list[PastDecision]:
    """List the newest answers first."""
    rows = await pool.fetch(_NEWEST, owner, limit)
    return [PastDecision.model_validate(dict(row)) for row in rows]
