"""Check a payment, remember the answer, and let a person answer a held one."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from typing import Any

import asyncpg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tillkeeper.adapters.ap2 import Mandate
from tillkeeper.contracts import (
    BudgetLeft,
    Decision,
    ErrorCode,
    NextAction,
    NextStep,
    PaymentRequest,
    Policy,
    Reason,
    ReasonCode,
    ScoredBy,
    TillkeeperError,
    Verdict,
    find_asset,
    issue_token,
    make_reason,
    read_policy,
    token_for,
)
from tillkeeper.contracts.token import hash_resource
from tillkeeper.contracts.types import MOST_MONEY
from tillkeeper.risk.decide import Choice, Question, State
from tillkeeper.risk.explain import Covers
from tillkeeper.risk.memory import Asked
from tillkeeper.risk.model import Risk, RiskModel
from tillkeeper.service import budget, lessons, mandates, metrics, questions, risk
from tillkeeper.service.config import (
    REPEAT_WINDOW,
    SIGNATURE_LIFE,
    TOKEN_LIFE,
    TOKEN_LIFE_AFTER_APPROVAL,
)
from tillkeeper.service.db import Connection, Pool, log_event
from tillkeeper.service.leaks import hide
from tillkeeper.service.login import AgentCaller, PersonCaller
from tillkeeper.service.rules import (
    Facts,
    Outcome,
    Stops,
    apply_rules,
    value_of,
    which_question,
)
from tillkeeper.service.sanctions import same_form, too_old
from tillkeeper.service.webhooks import announce

CHECK_AGAIN = timedelta(seconds=15)
MILLIONTH = Decimal("0.000001")
DRY_RUN = "dry_run"
"""The decision ID of a dry run. No real decision has it."""
_STOP = NextStep(action=NextAction.STOP)
_SAVE = """
WITH decided AS (
    INSERT INTO decisions (decision_id, owner, agent, retry_key, request_hash, request,
        resource_hash, answer, verdict, decided_at, answer_by, place, question_id)
    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
)
INSERT INTO seen (decision_id, at, features, numbers, amount, could_lose, model, chance)
SELECT $1, $10, $14, $15, $16, $17, $18, $19 WHERE $14::text IS NOT NULL
"""

read_policy_once = lru_cache(maxsize=1024)(read_policy)


async def load_policy(connection: Connection, owner: str) -> Policy:
    """Return the policy in force."""
    text = await connection.fetchval(
        "SELECT text FROM policies WHERE owner = $1 ORDER BY version DESC LIMIT 1", owner
    )
    if text is None:
        raise TillkeeperError(ErrorCode.UNAVAILABLE)
    return read_policy_once(text)


async def find_first_payment(
    connection: Connection, request: PaymentRequest, now: datetime
) -> datetime | None:
    """Look for the same payment, made a short time ago, that the agent wrongly thinks failed.

    A seller can take the money and say that the payment failed. A slow network does the same
    without a lie. When an agent reports a failure, the settler looks at the chain at once.
    """
    made_at: datetime | None = await connection.fetchval(
        "SELECT max(d.decided_at) FROM decisions d JOIN ledger l USING (decision_id)"
        " WHERE d.owner = $1 AND d.agent = $2 AND d.resource_hash = $3 AND d.decided_at > $4"
        " AND d.reported = 'payment_failed' AND l.state = 'spent'"
        " AND d.request ->> 'payee' = $5 AND d.request ->> 'amount' = $6"
        " AND d.request ->> 'asset' = $7 AND d.request ->> 'network' = $8",
        request.owner,
        request.agent,
        hash_resource(request.resource),
        now - REPEAT_WINDOW,
        request.payee,
        str(request.amount),
        request.asset,
        request.network,
    )
    return made_at


async def load_stops(connection: Connection, owner: str, payee: str) -> tuple[Stops, bool]:
    """Return what the owner has stopped, and whether the payee is on the sanctions list."""
    rows = await connection.fetch(
        "SELECT kind, target FROM stops WHERE owner = $1"
        " UNION ALL SELECT 'sanctioned', address FROM sanctioned WHERE address = $2",
        owner,
        same_form(payee),
    )
    by_kind: dict[str, set[str]] = {k: set() for k in ("all", "agent", "payee", "sanctioned")}
    for row in rows:
        by_kind[row["kind"]].add(row["target"])
    stops = Stops(bool(by_kind["all"]), by_kind["agent"], by_kind["payee"])
    return stops, bool(by_kind["sanctioned"])


def _hidden(request: PaymentRequest) -> dict[str, Any]:
    """Return the request as we store it, with secrets and personal data hidden.

    The mandate stays, because it is checked again when a person has said yes.
    """
    data: dict[str, Any] = request.model_dump(mode="json", exclude_none=True)
    for name in ("resource", "task", "payee_name", "note"):
        if name in data:
            data[name] = hide(data[name])
    return data


def _for_people(stored: dict[str, Any]) -> dict[str, Any]:
    """Leave the mandate out of logs and messages. It can name a person or a card."""
    return {name: value for name, value in stored.items() if name != "mandate"}


def _next_step(request: PaymentRequest, policy: Policy, outcome: Outcome) -> NextStep:
    """For a blocked payment: stop, or ask for a price that would fit."""
    fits = outcome.largest_that_fits
    if fits is None:
        return _STOP
    one_unit = value_of(request.model_copy(update={"amount": 1}), policy)
    units = int(fits // one_unit) if one_unit else 0
    if units < 1:
        return _STOP
    return NextStep(action=NextAction.ASK_LOWER_PRICE, max_amount=units)


def _expected_loss(found: Risk, request: PaymentRequest, policy: Policy) -> Decimal:
    amount = value_of(request, policy) or Decimal(0)
    chance = Decimal(repr(round(found.chance, 6)))
    return min(amount * chance, MOST_MONEY).quantize(MILLIONTH)


@dataclass(frozen=True)
class Judged:
    """What the rules and the model think of one request."""

    request: PaymentRequest
    outcome: Outcome
    choice: Choice | None
    """What the model thinks, and the question to a person that this payment belongs to."""
    asked: Asked | None
    """What the model saw, so that it can be remembered if the payment is let through."""
    lines: tuple[budget.Line, ...]
    """How much of each limit was used before this payment."""
    new_payee: bool = False
    """No person has approved the payee, and the owner has a limit for such payees."""
    questions: tuple[Question, ...] = ()
    """What a person was asked about this agent."""
    model: str | None = None
    """The version of the model that was asked."""
    mandate: Mandate | None = None
    """The signed mandate, if there is a good one."""


@dataclass(frozen=True)
class _Waiting:
    """The question that a held payment waits for."""

    question_id: str
    answer_by: datetime
    new: Covers | None = None
    """What the answer will count for, if this question was just opened."""


def _left_after(judged: Judged, policy: Policy) -> tuple[BudgetLeft, ...]:
    """Say what is left of each limit once this payment is set aside."""
    amount = value_of(judged.request, policy) or Decimal(0)
    return tuple(line.after(amount).show() for line in judged.lines)


# The empty text keeps Postgres from using an index on the owner. For a new owner, it thinks that
# there is hardly anything to read, and then reads every answer that the owner ever got.
FIND_RETRY = "SELECT * FROM decisions WHERE owner || '' = $1 AND agent = $2 AND retry_key = $3"


class Checks:
    """Everything that can happen to a payment request."""

    def __init__(
        self,
        pool: Pool,
        token_key: Ed25519PrivateKey,
        model: RiskModel | None = None,
        *,
        sanctions_within: timedelta | None = None,
    ) -> None:
        """Set up the checks. Without a model, only the exact rules decide."""
        self._pool = pool
        self._token_key = token_key
        self._model = model
        self._sanctions_within = sanctions_within

    def use(self, model: RiskModel) -> None:
        """Let another model decide from now on."""
        self._model = model

    async def check(self, agent: AgentCaller, request: PaymentRequest) -> Decision:
        """Answer one payment request. The same retry key always gets the same answer."""
        request_hash = hashlib.sha256(request.model_dump_json().encode()).digest()
        async with self._pool.acquire() as connection, connection.transaction():
            now = await budget.lock_owner(connection, agent.owner)
            seen = await connection.fetchrow(
                FIND_RETRY, agent.owner, agent.agent, request.retry_key
            )
            if seen is not None:
                if seen["request_hash"] != request_hash:
                    raise TillkeeperError(ErrorCode.RETRY_KEY_REUSED)
                return await self._current(connection, seen, now)

            policy = await load_policy(connection, agent.owner)
            judged = await self._judge(connection, agent, request, policy, now, approved=False)
            decision = self._decide(request, policy, judged, now)
            answer = decision.model_dump(mode="json")
            asked = None
            if decision.decision is Verdict.HOLD:
                asked = await self._ask_person(connection, judged, policy, now)
            stored, resource_hash = _hidden(request), hash_resource(request.resource)
            await connection.execute(
                _SAVE,
                decision.decision_id,
                agent.owner,
                agent.agent,
                request.retry_key,
                request_hash,
                stored,
                resource_hash,
                answer,
                decision.decision.value,
                now,
                asked.answer_by if asked else None,
                agent.place,
                asked.question_id if asked else None,
                *self._seen(judged),
            )
            await log_event(
                connection,
                at=now,
                owner=agent.owner,
                kind="check",
                actor=f"agent:{agent.agent}",
                decision_id=decision.decision_id,
                data={"request": _for_people(stored), "answer": answer},
            )
            if asked is not None:
                await self._announce(connection, agent, stored, answer, asked, now)
            if decision.decision is Verdict.ALLOW:
                decision = await self._grant(
                    connection, decision, judged, policy, resource_hash, now, TOKEN_LIFE
                )
        metrics.count(decision)
        return decision

    async def preview(self, agent: AgentCaller, request: PaymentRequest) -> Decision:
        """Say what the answer would be now. Set nothing aside and record nothing."""
        async with self._pool.acquire() as connection, connection.transaction(readonly=True):
            now: datetime = await connection.fetchval("SELECT clock_timestamp()")
            policy = await load_policy(connection, agent.owner)
            judged = await self._judge(connection, agent, request, policy, now, approved=False)
            return self._decide(request, policy, judged, now, decision_id=DRY_RUN)

    async def get(self, owner: str, agent: str | None, decision_id: str) -> Decision:
        """Return the current answer. An agent can see only its own."""
        async with self._pool.acquire() as connection, connection.transaction():
            now = await budget.lock_owner(connection, owner)
            row = await self._find(connection, owner, decision_id)
            if agent is not None and row["agent"] != agent:
                raise TillkeeperError(ErrorCode.NOT_FOUND)
            return await self._current(connection, row, now)

    async def answer(self, person: PersonCaller, decision_id: str, *, approve: bool) -> Decision:
        """Let a person approve or refuse a held payment, and others that wait for the same answer.

        The person looked at this payment. So it goes through if the exact rules allow it, whatever
        the model thinks. The others are judged again when their agent comes back for them.
        """
        async with self._pool.acquire() as connection, connection.transaction():
            now = await budget.lock_owner(connection, person.owner)
            row = await self._find(connection, person.owner, decision_id)
            if row["verdict"] != Verdict.HOLD or row["answer_by"] <= now:
                raise TillkeeperError(ErrorCode.ALREADY_ANSWERED)
            actor = f"person:{person.name}"
            request = PaymentRequest.model_validate(row["request"])
            policy = await load_policy(connection, person.owner)
            if not await questions.answer(
                connection,
                row["question_id"],
                person.name,
                now,
                approve=approve,
                amount=float(value_of(request, policy) or 0),
                collect_until=now + TOKEN_LIFE_AFTER_APPROVAL,
            ):
                raise TillkeeperError(ErrorCode.ALREADY_ANSWERED)
            if not approve:
                refused = make_reason(ReasonCode.REFUSED_BY_PERSON)
                return await self._close(connection, row, refused, actor, now)
            caller = AgentCaller("", row["owner"], row["agent"], row["place"])
            judged = await self._judge(connection, caller, request, policy, now, approved=True)
            decision = self._decide(
                request, policy, judged, now, decision_id=decision_id, approved=True
            )
            await self._save(connection, decision, actor, now)
            if decision.decision is not Verdict.ALLOW:
                return decision
            fingerprint, life = row["resource_hash"], TOKEN_LIFE_AFTER_APPROVAL
            return await self._grant(connection, decision, judged, policy, fingerprint, now, life)

    async def report(self, agent: AgentCaller, decision_id: str, outcome: str) -> bool:
        """Note what the agent says about a payment. The last report counts.

        Returns False if the agent said the same before.
        """
        async with self._pool.acquire() as connection, connection.transaction():
            now = await budget.lock_owner(connection, agent.owner)
            row = await self._find(connection, agent.owner, decision_id)
            if row["agent"] != agent.agent:
                raise TillkeeperError(ErrorCode.NOT_FOUND)
            await connection.execute(
                "UPDATE decisions SET reported = $2 WHERE decision_id = $1", decision_id, outcome
            )
            await log_event(
                connection,
                at=now,
                owner=agent.owner,
                kind="outcome",
                actor=f"agent:{agent.agent}",
                decision_id=decision_id,
                data={"outcome": outcome},
            )
            is_news = bool(row["reported"] != outcome)
            if is_news and self._model is not None:
                payee = row["request"]["payee"]
                await risk.hear(connection, agent.owner, agent.agent, payee, outcome)
        return is_news

    async def close_late_holds(self) -> int:
        """Block every held payment that nobody answered in time."""
        async with self._pool.acquire() as connection:
            rows = await connection.fetch(
                "SELECT owner, decision_id FROM decisions"
                " WHERE verdict = 'hold' AND answer_by <= clock_timestamp() LIMIT 1000"
            )
        for row in rows:
            await self.get(row["owner"], None, row["decision_id"])
        return len(rows)

    @staticmethod
    def _seen(judged: Judged) -> tuple[object, ...]:
        """Return what the model saw, for the table `seen`. Empty if it was not asked."""
        numbers = judged.choice.risk.numbers if judged.choice else ()
        if not numbers or not judged.asked or not judged.choice:
            return (None,) * 6
        return (
            lessons.FEATURES_ID,
            lessons.pack(numbers),
            judged.asked[2].usd,
            float(budget.most_it_could_lose(judged.lines)),
            judged.model,
            judged.choice.risk.chance,
        )

    # Everything below runs inside a transaction that holds the owner's lock.

    async def _judge(
        self,
        connection: Connection,
        agent: AgentCaller,
        request: PaymentRequest,
        policy: Policy,
        now: datetime,
        *,
        approved: bool,
    ) -> Judged:
        lines = await budget.read_lines(connection, agent.owner, agent.agent, policy, now)
        stops, sanctioned = await load_stops(connection, agent.owner, request.payee)
        asked = choice = None
        model = self._model  # Another one may take over while we wait for the database.
        known = await questions.that_count(connection, agent.owner, agent.agent, now)
        new_payee, amount = None, value_of(request, policy)
        if amount is not None:
            new_payee = await budget.read_new_payee(
                connection, agent.owner, request.payee, amount, policy, now
            )
        # A request can name anybody. What we look up is always about the agent that asks.
        own = request.model_copy(update={"owner": agent.owner, "agent": agent.agent})
        mandate, mandate_problem = await mandates.look(connection, own, policy, now)
        if model is not None:
            asked = await risk.look(connection, own, policy, now, agent.place)
            if asked is not None:
                choice = risk.judge(model, asked, policy, lines, known, approved=approved)
        facts = Facts(
            now=now,
            owner=agent.owner,
            agent=agent.agent,
            policy=policy,
            stops=stops,
            payee_sanctioned=sanctioned,
            sanctions_unknown=await too_old(connection, self._sanctions_within),
            paid_before_at=await find_first_payment(connection, own, now),
            mandate_problem=mandate_problem,
            risk=choice.risk if choice else None,
            lines=tuple(lines),
            new_payee=new_payee,
            approved=approved,
        )
        outcome = apply_rules(request, facts)
        is_new = new_payee is not None and not approved
        return Judged(
            request,
            outcome,
            choice,
            asked,
            facts.lines,
            is_new,
            tuple(known),
            model.version if model else None,
            mandate,
        )

    async def _ask_person(
        self, connection: Connection, judged: Judged, policy: Policy, now: datetime
    ) -> _Waiting:
        """Find the question that this payment waits for, or open a new one."""
        request, choice = judged.request, judged.choice
        joins, covers = which_question(judged.outcome, choice, judged.questions, request.payee)
        if joins is not None:
            question_id = joins.question_id
            return _Waiting(question_id, await questions.closes_at(connection, question_id))
        until = now + timedelta(minutes=policy.approval.answer_within_minutes)
        question_id = await questions.ask(
            connection,
            request.owner,
            request.agent,
            covers,
            request.payee,
            float(value_of(request, policy) or 0),
            choice.risk.chance if choice else 0.0,
            now,
            until,
        )
        return _Waiting(question_id, until, covers)

    @staticmethod
    async def _announce(
        connection: Connection,
        agent: AgentCaller,
        request: dict[str, Any],
        answer: dict[str, Any],
        asked: _Waiting,
        now: datetime,
    ) -> None:
        """Tell the owner's systems that a person must look at something new."""
        if asked.new is None:
            return
        held = {
            "question_id": asked.question_id,
            "decision": answer,
            "agent": agent.agent,
            "request": _for_people(request),
            "answer_by": asked.answer_by,
            "covers": asked.new,
        }
        data = questions.show(held).model_dump(mode="json")
        await announce(connection, agent.owner, "hold.opened", data, now)

    def _decide(
        self,
        request: PaymentRequest,
        policy: Policy,
        judged: Judged,
        now: datetime,
        *,
        decision_id: str | None = None,
        approved: bool = False,
    ) -> Decision:
        outcome, choice = judged.outcome, judged.choice
        found = choice.risk if choice else None
        if outcome.verdict is Verdict.HOLD:
            next_step = NextStep(action=NextAction.WAIT, check_again_at=now + CHECK_AGAIN)
        elif outcome.verdict is Verdict.BLOCK:
            next_step = _next_step(request, policy, outcome)
        elif request.expires_at is not None and request.expires_at <= now:
            # Only after a person said yes. The signer makes sure that the payee is the same and
            # that the price is not higher.
            next_step = NextStep(action=NextAction.GET_NEW_QUOTE, max_amount=request.amount)
        else:
            next_step = NextStep(action=NextAction.PAY)
        fine = ReasonCode.WITHIN_LIMITS
        if approved:
            fine = ReasonCode.APPROVED_BY_PERSON
        elif choice and choice.question:
            fine = ReasonCode.CLEARED_BY_PERSON
        good = [make_reason(fine)]
        if judged.mandate is not None:
            good.append(make_reason(ReasonCode.MANDATE_MATCHES))
        asset = find_asset(request.network, request.asset)
        return Decision(
            decision_id=decision_id or f"dec_{secrets.token_hex(12)}",
            decision=outcome.verdict,
            currency=policy.currency,
            amount_shown=asset.show(request.amount) if asset else f"{request.amount} units",
            reasons=outcome.reasons[:3] or tuple(good),
            next_step=next_step,
            scored_by=ScoredBy.RULES if found is None else ScoredBy.MODEL,
            budget_left=_left_after(judged, policy) if outcome.verdict is Verdict.ALLOW else (),
            risk_score=None if found is None else round(found.chance, 6),
            expected_loss=None if found is None else _expected_loss(found, request, policy),
            decided_at=now,
        )

    async def _grant(
        self,
        connection: Connection,
        decision: Decision,
        judged: Judged,
        policy: Policy,
        resource_hash: str | None,
        now: datetime,
        life: timedelta,
    ) -> Decision:
        """Set the money aside, remember the payment, and return the decision with its token."""
        request, token_id = judged.request, f"tok_{secrets.token_hex(12)}"
        amount = value_of(request, policy)
        if amount is None:
            raise TillkeeperError(ErrorCode.INTERNAL_ERROR)
        owner, agent = request.owner, request.agent
        await budget.reserve(
            connection,
            decision_id=decision.decision_id,
            owner=owner,
            family=policy.family(agent),
            amount=amount,
            token_id=token_id,
            token_issued_at=now,
            token_expires_at=now + life,
            settle_by=now + life + SIGNATURE_LIFE,
            new_payee=judged.new_payee,
        )
        if judged.mandate is not None:
            await mandates.remember(connection, owner, decision.decision_id, judged.mandate, now)
        if judged.asked is not None:
            await risk.learn(connection, judged.asked)
        return self._with_token(decision, request, resource_hash, token_id, now, now + life)

    def _with_token(
        self,
        decision: Decision,
        request: PaymentRequest,
        resource_hash: str | None,
        token_id: str,
        issued_at: datetime,
        expires_at: datetime,
    ) -> Decision:
        """Sign the approval. We never store a token: the same fields always give the same one."""
        token = token_for(
            request,
            token_id=token_id,
            decision_id=decision.decision_id,
            issued_at=issued_at,
            expires_at=expires_at,
        ).model_copy(update={"resource_hash": resource_hash})
        return decision.model_copy(
            update={
                "approval_token": issue_token(token, self._token_key),
                "token_expires_at": expires_at,
            }
        )

    async def _find(self, connection: Connection, owner: str, decision_id: str) -> asyncpg.Record:
        row = await connection.fetchrow(
            "SELECT * FROM decisions WHERE decision_id = $1 AND owner = $2", decision_id, owner
        )
        if row is None:
            raise TillkeeperError(ErrorCode.NOT_FOUND)
        return row

    async def _current(
        self, connection: Connection, row: asyncpg.Record, now: datetime
    ) -> Decision:
        """Return a saved decision as it stands now."""
        if row["verdict"] == Verdict.HOLD:
            return await self._still_held(connection, row, now)
        decision = Decision.model_validate(row["answer"])
        if decision.decision is not Verdict.ALLOW:
            return decision
        held = await connection.fetchrow(
            "SELECT token_id, token_issued_at, token_expires_at FROM ledger WHERE decision_id = $1",
            decision.decision_id,
        )
        if held is None:
            raise TillkeeperError(ErrorCode.INTERNAL_ERROR)
        request = PaymentRequest.model_validate(row["request"])
        return self._with_token(decision, request, row["resource_hash"], *held)

    async def _still_held(
        self, connection: Connection, row: asyncpg.Record, now: datetime
    ) -> Decision:
        """See if a held payment has its answer by now."""
        question_id: str = row["question_id"]
        said = await questions.answer_to(connection, question_id)
        if said is not None and said[0] is State.REFUSED:
            refused = make_reason(ReasonCode.REFUSED_BY_PERSON)
            return await self._close(connection, row, refused, f"person:{said[1]}", now)
        if row["answer_by"] <= now:
            await questions.give_up(connection, question_id, now)
            why = ReasonCode.NOT_COLLECTED if said else ReasonCode.NO_ANSWER
            return await self._close(connection, row, make_reason(why), "clock", now)
        if said is not None:
            return await self._collect(connection, row, f"person:{said[1]}", now)
        again = NextStep(action=NextAction.WAIT, check_again_at=now + CHECK_AGAIN)
        return Decision.model_validate(row["answer"]).model_copy(update={"next_step": again})

    async def _collect(
        self, connection: Connection, row: asyncpg.Record, actor: str, now: datetime
    ) -> Decision:
        """A person said yes to a payment like this one. Judge this one again."""
        request = PaymentRequest.model_validate(row["request"])
        policy = await load_policy(connection, row["owner"])
        caller = AgentCaller("", row["owner"], row["agent"], row["place"])
        judged = await self._judge(connection, caller, request, policy, now, approved=False)
        decision = self._decide(request, policy, judged, now, decision_id=row["decision_id"])
        if decision.decision is Verdict.HOLD:
            # The yes does not reach this far, for example because this payment is larger.
            asked = await self._ask_person(connection, judged, policy, now)
            answer = decision.model_dump(mode="json")
            await connection.execute(
                "UPDATE decisions SET answer = $2, question_id = $3, answer_by = $4"
                " WHERE decision_id = $1",
                decision.decision_id,
                answer,
                asked.question_id,
                asked.answer_by,
            )
            await self._announce(connection, caller, row["request"], answer, asked, now)
            return decision
        await self._save(connection, decision, actor, now)
        if decision.decision is Verdict.BLOCK:
            return decision
        fingerprint, life = row["resource_hash"], TOKEN_LIFE_AFTER_APPROVAL
        return await self._grant(connection, decision, judged, policy, fingerprint, now, life)

    async def _close(
        self,
        connection: Connection,
        row: asyncpg.Record,
        reason: Reason,
        actor: str,
        now: datetime,
    ) -> Decision:
        decision = Decision.model_validate(
            row["answer"]
            | {
                "decision": Verdict.BLOCK,
                "reasons": [reason],
                "next_step": _STOP,
                "decided_at": now,
            }
        )
        await self._save(connection, decision, actor, now)
        return decision

    async def _save(
        self, connection: Connection, decision: Decision, actor: str, now: datetime
    ) -> None:
        """Save the final answer to a held payment and log it."""
        answer = decision.model_dump(mode="json")
        owner = await connection.fetchval(
            "UPDATE decisions SET answer = $2, verdict = $3, answer_by = NULL"
            " WHERE decision_id = $1 AND verdict = 'hold' RETURNING owner",
            decision.decision_id,
            answer,
            decision.decision.value,
        )
        await log_event(
            connection,
            at=now,
            owner=owner,
            kind="hold_answered",
            actor=actor,
            decision_id=decision.decision_id,
            data={"answer": answer},
        )
