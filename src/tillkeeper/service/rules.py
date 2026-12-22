"""Exact rules. Each looks at facts and gives a reason to hold or block, or nothing."""

from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from tillkeeper.contracts import (
    PaymentRequest,
    Policy,
    Reason,
    ReasonCode,
    Verdict,
    find_asset,
    make_reason,
    strictest,
)
from tillkeeper.risk.model import Risk
from tillkeeper.service.budget import Line, levels
from tillkeeper.service.leaks import has_personal_data, has_secret


@dataclass(frozen=True)
class Stops:
    """What the owner has stopped."""

    everything: bool = False
    agents: Collection[str] = ()
    payees: Collection[str] = ()


@dataclass(frozen=True)
class Facts:
    """What Tillkeeper knows for itself. None of it comes from the agent's words."""

    now: datetime
    owner: str
    agent: str
    """The agent that is logged in."""
    policy: Policy
    stops: Stops = Stops()
    payee_sanctioned: bool = False
    """The payee is on the US sanctions list. No owner or person can allow it."""
    paid_before_at: datetime | None = None
    """When the same payment was made. The agent said that it failed, but the money left."""
    risk: Risk | None = None
    """What the risk model thinks, if it was used."""
    lines: tuple[Line, ...] = ()
    approved: bool = False
    """A person has said yes to this exact payment."""


@dataclass(frozen=True)
class Finding:
    """One rule that fired."""

    verdict: Verdict
    reason: Reason
    fits: Decimal | None = None
    """For limits: the largest amount that would fit."""
    by_model: bool = False
    """The risk model said this, not an exact rule."""


@dataclass(frozen=True)
class Outcome:
    """What all the rules say together."""

    findings: tuple[Finding, ...] = field(default=())

    @property
    def verdict(self) -> Verdict:
        """The strictest answer of any rule."""
        return strictest(f.verdict for f in self.findings)

    @property
    def reasons(self) -> tuple[Reason, ...]:
        """Reasons for the verdict first, then the others."""
        ranked = sorted(self.findings, key=lambda f: f.verdict is not self.verdict)
        return tuple(f.reason for f in ranked)

    @property
    def needs_own_answer(self) -> bool:
        """An exact rule wants a person to look at this very payment."""
        return any(f.verdict is Verdict.HOLD and not f.by_model for f in self.findings)

    @property
    def largest_that_fits(self) -> Decimal | None:
        """The largest amount that would pass, if the amount is the only problem."""
        blocking = [f for f in self.findings if f.verdict is Verdict.BLOCK]
        sizes = [f.fits for f in blocking if f.fits is not None]
        return min(sizes) if sizes and len(sizes) == len(blocking) else None


def value_of(request: PaymentRequest, policy: Policy) -> Decimal | None:
    """Work out what the payment is worth in the owner's currency."""
    asset = find_asset(request.network, request.asset)
    if asset is None:
        return None
    rate = Decimal(1) if asset.currency == policy.currency else policy.rates.get(asset.currency)
    return None if rate is None else asset.amount(request.amount) * rate


def _block(code: ReasonCode) -> Finding:
    return Finding(Verdict.BLOCK, make_reason(code))


def _identity(request: PaymentRequest, facts: Facts) -> Iterator[Finding]:
    line = facts.policy.family(facts.agent)
    parent = line[1] if len(line) > 1 else None
    if (request.owner, request.agent) != (facts.owner, facts.agent) or (
        request.parent_agent is not None and request.parent_agent != parent
    ):
        yield _block(ReasonCode.IDENTITY_MISMATCH)


def _stops(request: PaymentRequest, facts: Facts) -> Iterator[Finding]:
    if facts.stops.everything:
        yield _block(ReasonCode.ALL_STOPPED)
    if any(name in facts.stops.agents for name in facts.policy.family(facts.agent)):
        yield _block(ReasonCode.AGENT_STOPPED)
    if request.payee in facts.stops.payees:
        yield _block(ReasonCode.PAYEE_STOPPED)


def _payee(request: PaymentRequest, facts: Facts) -> Iterator[Finding]:
    if facts.payee_sanctioned:
        yield _block(ReasonCode.PAYEE_SANCTIONED)
    if request.payee in facts.policy.payees.blocked:
        yield _block(ReasonCode.PAYEE_BLOCKED)
    if facts.policy.payees.only_allowed and request.payee not in facts.policy.payees.allowed:
        yield _block(ReasonCode.PAYEE_NOT_ON_LIST)


def _offer(request: PaymentRequest, facts: Facts) -> Iterator[Finding]:
    if facts.approved:
        return  # The price may have expired while we waited for the person. See `NextStep`.
    if request.expires_at is not None and request.expires_at <= facts.now:
        yield _block(ReasonCode.OFFER_EXPIRED)


def _repeats(request: PaymentRequest, facts: Facts) -> Iterator[Finding]:
    del request
    if facts.paid_before_at is not None:
        ago = facts.now - facts.paid_before_at
        yield Finding(Verdict.BLOCK, make_reason(ReasonCode.DUPLICATE_PAYMENT, ago=ago))


def _secrets(request: PaymentRequest, facts: Facts) -> Iterator[Finding]:
    words = [request.note or "", request.payee_name or ""]
    address = request.resource or ""
    if has_secret(address, is_address=True) or any(map(has_secret, words)):
        yield _block(ReasonCode.SECRET_IN_PAYMENT)
    elif any(map(has_personal_data, [address, *words])) and not facts.approved:
        yield Finding(Verdict.HOLD, make_reason(ReasonCode.SECRET_IN_PAYMENT))


def approval_limit(policy: Policy, agent: str) -> Decimal | None:
    """Return the lowest approval limit of the owner, the agent and its parents."""
    own = [policy.agents.get(name) for name in policy.family(agent)]
    limits = [policy.approval.above, *(a.approval_above for a in own if a is not None)]
    return min((limit for limit in limits if limit is not None), default=None)


def _amount(request: PaymentRequest, facts: Facts) -> Iterator[Finding]:
    allowed = {(a.network, a.asset) for a in facts.policy.assets}
    amount = value_of(request, facts.policy)
    if amount is None or (request.network, request.asset) not in allowed:
        yield _block(ReasonCode.ASSET_NOT_ALLOWED)
        return
    caps = [limits.per_payment for _, _, limits in levels(facts.policy, facts.agent)]
    cap = min((c for c in caps if c is not None), default=None)
    if cap is not None and amount > cap:
        yield Finding(
            Verdict.BLOCK, make_reason(ReasonCode.OVER_PAYMENT_LIMIT, limit=cap), fits=cap
        )
    over = [line for line in facts.lines if amount > line.left]
    if over:
        tight = min(over, key=lambda line: line.left)
        yield Finding(
            Verdict.BLOCK,
            make_reason(ReasonCode.OVER_BUDGET, limit=tight.limit, window=tight.window),
            fits=tight.left,
        )
    above = approval_limit(facts.policy, facts.agent)
    if above is not None and amount > above and not facts.approved:
        yield Finding(Verdict.HOLD, make_reason(ReasonCode.NEEDS_APPROVAL, limit=above))


def _risk(request: PaymentRequest, facts: Facts) -> Iterator[Finding]:
    del request
    risk = facts.risk
    if risk is None or risk.verdict is Verdict.ALLOW:
        return
    for reason in risk.reasons:
        yield Finding(risk.verdict, reason, by_model=True)


type Rule = Callable[[PaymentRequest, Facts], Iterator[Finding]]
RULES: tuple[Rule, ...] = (_identity, _stops, _payee, _offer, _repeats, _secrets, _amount, _risk)


LIMITS: tuple[Rule, ...] = (_amount,)
"""Only what an owner sets as a number: a limit for one payment, budgets and approvals."""

MODEL: tuple[Rule, ...] = (_risk,)
"""Only the risk model, to measure what it does alone."""


def apply_rules(request: PaymentRequest, facts: Facts, rules: Iterable[Rule] = RULES) -> Outcome:
    """Run every rule. All of them run, so the owner sees every problem at once."""
    return Outcome(tuple(finding for rule in rules for finding in rule(request, facts)))
