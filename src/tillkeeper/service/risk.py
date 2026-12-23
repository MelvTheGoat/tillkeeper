"""Connects the risk model to the database.

Reading takes one query and learning takes one. Both run while the owner's lock is held, so two
payments at the same moment cannot both look like the first one.
"""

import ipaddress
import logging
import statistics
from collections.abc import Callable, Collection, Sequence
from datetime import datetime
from hashlib import blake2b

from pydantic_core import from_json, to_json

from tillkeeper.contracts import PaymentRequest, Policy, Verdict
from tillkeeper.risk.decide import Choice, Question, costs_for, decide
from tillkeeper.risk.features import FEWEST_OWNERS
from tillkeeper.risk.memory import (
    NO_PRICE_FACTS,
    AgentMemory,
    Around,
    Asked,
    PayeeFacts,
    PriceFacts,
    offer_of,
    over_quote,
)
from tillkeeper.risk.model import Risk, RiskModel
from tillkeeper.service.budget import Line, most_it_could_lose
from tillkeeper.service.db import Connection
from tillkeeper.service.metrics import MODEL_FAILED
from tillkeeper.service.rules import approval_limit, value_of

log = logging.getLogger("tillkeeper")

MANY_OWNERS = 30
"""An assumption. With fewer owners, "nobody else pays this payee" says nothing about it."""

_LOOK = """
SELECT
    (SELECT memory FROM agent_memory WHERE owner = $1 AND agent = $2) AS memory,
    (SELECT coalesce(sum(payments), 0)::bigint FROM paid_payees
        WHERE payee = $3 AND owner = $1 AND agent <> $2) AS owner_count,
    (SELECT count(*) FROM (SELECT 1 FROM owners LIMIT $5) o) AS owners,
    (SELECT count(DISTINCT owner) FROM
        (SELECT owner FROM paid_payees WHERE payee = $3 AND owner <> $1 LIMIT 1000) p) AS others,
    (SELECT array_agg(usd) FROM
        (SELECT usd FROM paid_prices WHERE offer = $4 AND owner <> $1 LIMIT 100) q) AS prices,
    facts.first_seen, facts.buyers_per_day, facts.came_back_share
FROM (SELECT 1) AS one LEFT JOIN payee_facts facts ON facts.payee = $3
"""
_LEARN = """
WITH remembered AS (
    INSERT INTO agent_memory VALUES ($1, $2, $3)
    ON CONFLICT (owner, agent) DO UPDATE SET memory = excluded.memory
), counted AS (
    INSERT INTO paid_payees VALUES ($4, $1, $2, 1)
    ON CONFLICT (payee, owner, agent) DO UPDATE SET payments = paid_payees.payments + 1
)
INSERT INTO paid_prices SELECT $5, $1, $6 WHERE $5::text IS NOT NULL
ON CONFLICT (offer, owner) DO UPDATE SET usd = excluded.usd
"""


def place_of(address: str | None) -> str | None:
    """Turn an internet address into a fingerprint of its wider network.

    An agent that moves to another data centre gets another place. One that only gets a new address
    in the same network does not.
    """
    try:
        found = ipaddress.ip_address(address or "")
    except ValueError:
        return None
    network = ipaddress.ip_network((found, 16 if found.version == 4 else 32), strict=False)
    return blake2b(str(network).encode(), digest_size=6).hexdigest()


async def look(
    connection: Connection,
    request: PaymentRequest,
    policy: Policy,
    now: datetime,
    place: str | None,
) -> Asked | None:
    """Gather everything that the model may see. Nothing, if we cannot tell what is being paid."""
    usd = float(value_of(request, policy) or 0)
    if not usd:
        return None
    offer = offer_of(request.resource)[1]
    row = await connection.fetchrow(
        _LOOK, request.owner, request.agent, request.payee, offer, MANY_OWNERS
    )
    if row is None:
        return None
    memory = AgentMemory.load(from_json(row["memory"])) if row["memory"] else AgentMemory()
    prices = row["prices"] or ()
    limit = approval_limit(policy, request.agent)
    around = Around(
        at=now.timestamp(),
        usd=usd,
        approval_limit=None if limit is None else float(limit),
        place=place,
        payee=PayeeFacts(
            owner_count=row["owner_count"],
            others=row["others"] if row["owners"] >= MANY_OWNERS else None,
            first_seen=row["first_seen"].timestamp() if row["first_seen"] else None,
            payers_per_day=row["buyers_per_day"],
            repeat_share=row["came_back_share"],
        ),
        price=PriceFacts(statistics.median(prices), len(prices))
        if len(prices) >= FEWEST_OWNERS
        else NO_PRICE_FACTS,
    )
    return request, memory, around


def judge(
    model: RiskModel,
    asked: Asked,
    policy: Policy,
    lines: Sequence[Line],
    questions: Collection[Question] = (),
    *,
    approved: bool = False,
) -> Choice | None:
    """Ask the model, and choose the answer that is expected to cost least.

    After a person has approved this payment, the model only gives its score. If the model fails,
    the exact rules still protect the payment.
    """
    request, memory, around = asked

    def ask_model(choose: Callable[[float], Verdict]) -> Risk:
        return model.judge(request, memory, around, choose)

    try:
        if approved or not policy.risk.act:
            return Choice(ask_model(lambda _: Verdict.ALLOW))
        could_lose, costs = float(most_it_could_lose(lines)), costs_for(policy)
        return decide(ask_model, request.payee, around.usd, could_lose, costs, questions)
    except Exception:
        log.exception("the risk model failed, so only the rules were used")
        MODEL_FAILED.inc()
        return None


async def learn(connection: Connection, asked: Asked) -> None:
    """Remember a payment that is let through."""
    request, memory, around = asked
    memory.learn(
        around.at, around.usd, request.payee, request.resource, around.place, over_quote(request)
    )
    await connection.execute(
        _LEARN,
        request.owner,
        request.agent,
        _write(memory),
        request.payee,
        offer_of(request.resource)[1],
        around.usd,
    )


async def hear(connection: Connection, owner: str, agent: str, payee: str, outcome: str) -> None:
    """Remember what an agent said about a payment. Only a complaint changes anything.

    The owner and the agent are the ones that asked, not the ones that the request names.
    """
    text = await connection.fetchval(
        "SELECT memory FROM agent_memory WHERE owner = $1 AND agent = $2", owner, agent
    )
    if text is None:
        return
    memory = AgentMemory.load(from_json(text))
    memory.hear(payee, outcome)
    await connection.execute(
        "UPDATE agent_memory SET memory = $3 WHERE owner = $1 AND agent = $2",
        owner,
        agent,
        _write(memory),
    )


def _write(memory: AgentMemory) -> str:
    return to_json(memory.save()).decode()
