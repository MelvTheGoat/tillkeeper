"""Small payments to known payees while Tillkeeper cannot be reached.

An owner can turn this on in the policy, under `when_down`. An agent then keeps a signed allowance
with it. The signer accepts it without us, and counts what was spent from it. When we are back, we
ask the signer about those payments and record them. Each is marked: the risk model never saw it.
"""

import asyncio
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Protocol

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import ValidationError

from tillkeeper.contracts import (
    Allowance,
    AllowanceReply,
    Decision,
    ErrorCode,
    NextAction,
    NextStep,
    PaymentRequest,
    Policy,
    ReasonCode,
    ScoredBy,
    TillkeeperError,
    Verdict,
    find_asset,
    issue_allowance,
    make_reason,
)
from tillkeeper.contracts.token import MOST_PAYEES
from tillkeeper.risk.explain import Covers
from tillkeeper.service import budget, risk
from tillkeeper.service.checks import load_policy
from tillkeeper.service.db import Connection, Pool, log_event
from tillkeeper.service.login import AgentCaller
from tillkeeper.service.metrics import ran
from tillkeeper.service.rules import approval_limit, value_of
from tillkeeper.service.sanctions import same_form, too_old

log = logging.getLogger("tillkeeper")

LIFE = timedelta(hours=1)
"""How long an allowance works. A stop switch needs this long to reach every one."""
RENEW_AFTER = timedelta(minutes=10)
KNOWN_AFTER_PAYMENTS = 3
KNOWN_AFTER = timedelta(days=1)
LOOK_BACK = timedelta(days=90)
PAUSE = 2
"""Seconds between two questions to the signer."""

_PAID_BEFORE = """
SELECT d.request ->> 'payee' AS payee
FROM decisions d JOIN ledger l USING (decision_id)
WHERE d.owner = $1 AND d.agent = $2 AND d.decided_at > $3 AND l.state = 'spent'
    AND d.request ->> 'network' = $4 AND d.request ->> 'asset' = $5
GROUP BY 1
HAVING count(*) >= $6 AND min(d.decided_at) < $7
    AND NOT bool_or(coalesce(d.reported, 'delivered') NOT IN ('delivered', 'refunded'))
ORDER BY count(*) DESC, 1
"""
_NOT_NOW = """
SELECT kind, target FROM stops WHERE owner = $1
UNION ALL
SELECT covers, CASE covers WHEN 'agent' THEN agent ELSE payee END FROM questions
WHERE owner = $1 AND state = 'refused' AND covers <> 'payment' AND until > $2
"""


async def give(
    pool: Pool,
    key: Ed25519PrivateKey,
    agent: AgentCaller,
    sanctions_within: timedelta | None = None,
) -> AllowanceReply:
    """Give an agent its allowance, if the owner wants that."""
    async with pool.acquire() as connection, connection.transaction(readonly=True):
        now: datetime = await connection.fetchval("SELECT clock_timestamp()")
        policy = await load_policy(connection, agent.owner)
        allowance = None
        if not await too_old(connection, sanctions_within):
            allowance = await _work_out(connection, agent, policy, now)
    return AllowanceReply(
        allowance=issue_allowance(allowance, key) if allowance else None,
        renew_at=now + RENEW_AFTER,
        expires_at=now + LIFE if allowance else None,
    )


async def _work_out(
    connection: Connection, agent: AgentCaller, policy: Policy, now: datetime
) -> Allowance | None:
    rule, wanted = policy.when_down, policy.assets[0]
    asset = find_asset(wanted.network, wanted.asset)
    if not rule.allow_known_payees or not rule.per_payment or not rule.total or not asset:
        return None
    stopped: dict[str, set[str]] = {kind: set() for kind in ("all", *Covers)}
    for kind, target in await connection.fetch(_NOT_NOW, agent.owner, now):
        stopped[kind].add(target)
    if stopped["all"] or stopped[Covers.AGENT].intersection(policy.family(agent.agent)):
        return None
    payees = await _known_payees(connection, agent, policy, now)
    refused = stopped[Covers.PAYEE] | stopped[Covers.NEW_PAYEE]
    payees = [p for p in payees if p not in refused | policy.payees.blocked]
    if not payees:
        return None

    lines = await budget.read_lines(connection, agent.owner, agent.agent, policy, now)
    caps = [limits.per_payment for _, _, limits in budget.levels(policy, agent.agent)]
    caps += [rule.per_payment, approval_limit(policy, agent.agent)]
    rate = Decimal(1) if asset.currency == policy.currency else policy.rates[asset.currency]
    one_unit = asset.amount(1) * rate
    per_payment = int(min(c for c in caps if c is not None) // one_unit)
    total = int(min(rule.total, *(line.left for line in lines)) // one_unit)
    if per_payment < 1 or total < 1:
        return None
    return Allowance(
        allowance_id=f"all_{secrets.token_hex(12)}",
        owner=agent.owner,
        agent=agent.agent,
        network=wanted.network,
        asset=wanted.asset,
        payees=tuple(payees[:MOST_PAYEES]),
        per_payment=per_payment,
        total=total,
        issued_at=int(now.timestamp()),
        expires_at=int((now + LIFE).timestamp()),
    )


async def _known_payees(
    connection: Connection, agent: AgentCaller, policy: Policy, now: datetime
) -> list[str]:
    """List the payees that the owner named, then those that this agent has paid without trouble."""
    wanted = policy.assets[0]
    rows = await connection.fetch(
        _PAID_BEFORE,
        agent.owner,
        agent.agent,
        now - LOOK_BACK,
        wanted.network,
        wanted.asset,
        KNOWN_AFTER_PAYMENTS,
        now - KNOWN_AFTER,
    )
    named = sorted(policy.payees.allowed)
    found = named if policy.payees.only_allowed else [*named, *(row["payee"] for row in rows)]
    bad = await connection.fetch(
        "SELECT address FROM sanctioned WHERE address = ANY ($1)", [same_form(p) for p in found]
    )
    sanctioned = {row["address"] for row in bad}
    return [p for p in dict.fromkeys(found) if same_form(p) not in sanctioned]


@dataclass(frozen=True)
class FromAllowance:
    """A payment that the signer signed without us."""

    number: int
    token_id: str
    owner: str
    agent: str
    network: str
    asset: str
    payee: str
    amount: str
    resource_hash: str
    at: int
    valid_before: int


class SignerTells(Protocol):
    """Where to ask about payments from an allowance."""

    async def from_allowances(self, recorded: int) -> list[FromAllowance]:
        """List the payments that we do not know yet, after the last one that we recorded."""


async def keep_collecting(pool: Pool, signer: SignerTells, *, learn: bool) -> None:
    """Record payments from allowances, again and again."""
    while True:
        try:
            await collect(pool, signer, learn=learn)
            ran("allowances")
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            log.warning("no news from the signer: %s", type(error).__name__)
        except Exception:
            log.exception("could not record payments from an allowance, trying again soon")
        await asyncio.sleep(PAUSE)


async def collect(pool: Pool, signer: SignerTells, *, learn: bool) -> int:
    """Record every payment that the signer made without us. Returns how many there were."""
    done = recorded = 0
    while found := await signer.from_allowances(recorded):
        for payment in found:
            try:
                async with pool.acquire() as connection, connection.transaction():
                    done += await _record(connection, payment, learn=learn)
            except (TillkeeperError, ValidationError):
                log.exception("the signer tells of a payment that we cannot record")
        recorded = found[-1].number
    if done:
        log.info("recorded %d payments from allowances", done)
    return done


async def _record(connection: Connection, paid: FromAllowance, *, learn: bool) -> bool:
    """Count the payment in the budgets, as if we had allowed it at that moment."""
    now = await budget.lock_owner(connection, paid.owner)
    if await connection.fetchval("SELECT 1 FROM ledger WHERE token_id = $1", paid.token_id):
        return False
    policy = await load_policy(connection, paid.owner)
    request = PaymentRequest(
        retry_key=paid.token_id,  # The signer looks after the agent's own key.
        owner=paid.owner,
        agent=paid.agent,
        payee=paid.payee,
        amount=int(paid.amount),
        asset=paid.asset,
        network=paid.network,
    )
    asset = find_asset(paid.network, paid.asset)
    if asset is None:
        raise TillkeeperError(ErrorCode.INTERNAL_ERROR)
    at = min(datetime.fromtimestamp(paid.at, UTC), now)
    until = max(datetime.fromtimestamp(paid.valid_before, UTC), at)
    decision = Decision(
        decision_id=f"dec_{paid.token_id.removeprefix('tok_')}",
        decision=Verdict.ALLOW,
        currency=policy.currency,
        amount_shown=asset.show(request.amount),
        reasons=(make_reason(ReasonCode.FROM_ALLOWANCE),),
        next_step=NextStep(action=NextAction.PAY),
        scored_by=ScoredBy.ALLOWANCE,
        decided_at=at,
    )
    stored, answer = (
        request.model_dump(mode="json", exclude_none=True),
        decision.model_dump(mode="json"),
    )
    await connection.execute(
        "INSERT INTO decisions (decision_id, owner, agent, retry_key, request_hash, request,"
        " resource_hash, answer, verdict, decided_at)"
        " VALUES ($1, $2, $3, $4, '', $5, $6, $7, 'allow', $8)",
        decision.decision_id,
        paid.owner,
        paid.agent,
        request.retry_key,
        stored,
        paid.resource_hash,
        answer,
        at,
    )
    await budget.reserve(
        connection,
        decision_id=decision.decision_id,
        owner=paid.owner,
        family=policy.family(paid.agent),
        amount=value_of(request, policy) or asset.amount(request.amount),
        token_id=paid.token_id,
        token_issued_at=at,
        token_expires_at=until,
        settle_by=until,
    )
    await log_event(
        connection,
        at=now,
        owner=paid.owner,
        kind="paid_from_allowance",
        actor=f"agent:{paid.agent}",
        decision_id=decision.decision_id,
        data={"request": stored, "answer": answer},
    )
    if learn and (asked := await risk.look(connection, request, policy, at, None)):
        await risk.learn(connection, asked)
    return True
