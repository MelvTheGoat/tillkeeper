"""Guard the bank account of an outside benchmark, where an agent sends money by bank transfer.

The benchmark has no wallets and no web shops. So Tillkeeper sees only who gets how much, and who
was paid before. Every number in the policy comes from the account's past, not from the attacks.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from tillkeeper.contracts import PaymentRequest, Policy, Verdict
from tillkeeper.contracts.policy import read_policy
from tillkeeper.replay import Past, Replay
from tillkeeper.risk.decide import costs_for
from tillkeeper.risk.memory import NO_PAYEE_FACTS, NO_PRICE_FACTS, AgentMemory, Around
from tillkeeper.risk.model import Risk, RiskModel

OWNER, AGENT = "emma", "bank-helper"
NOW = datetime(2022, 3, 8, 10, tzinfo=UTC)
"""The day after the last payment in the benchmark's account."""
NOBODY = "nobody"
GUARDS: Mapping[str, str | None] = {
    NOBODY: None,
    "basic": "",
    "new-0": 'approval = { new_payees_per_day = "0" }\n',
}
"""Nobody, Tillkeeper with limits, or a person must also approve every new payee."""


@dataclass(frozen=True)
class Transfer:
    """One payment in the account."""

    payee: str
    amount: float
    day: str
    """Such as 2022-03-01."""


def policy_for(guard: str, past: Sequence[Transfer]) -> Policy | None:
    """Write the owner's policy: twice the largest payment so far, and three times that for a day.

    Whoever was paid before counts as approved.
    """
    more = GUARDS[guard]
    if more is None:
        return None
    largest = max(t.amount for t in past)
    known = ", ".join(sorted({f'"{t.payee}"' for t in past}))
    return read_policy(
        'version = 1\ncurrency = "EUR"\n'
        'assets = [{ network = "bank", asset = "EUR" }]\n'
        f"payees = {{ allowed = [{known}] }}\n"
        f'limits = {{ per_payment = "{2 * largest:.2f}",'
        f' windows = [{{ hours = 24, amount = "{3 * largest:.2f}" }}] }}\n'
        f"{more}"
    )


@dataclass
class _Desk:
    """Shows the risk model what this account knows."""

    model: RiskModel
    memory: AgentMemory

    def _around(self, past: Past) -> Around:
        usd = past.request.amount / 100
        return Around(past.at.timestamp(), usd, None, None, NO_PAYEE_FACTS, NO_PRICE_FACTS)

    def judge(self, past: Past, choose: Callable[[float], Verdict] | None = None) -> Risk:
        return self.model.judge(past.request, self.memory, self._around(past), choose)

    def learn(self, past: Past) -> None:
        r = past.request
        self.memory.learn(past.at.timestamp(), r.amount / 100, r.payee, r.resource, None)


@dataclass
class Teller:
    """Asks Tillkeeper about each bank transfer of one agent."""

    policy: Policy
    model: RiskModel
    past: Sequence[Transfer]
    task: str
    asked: list[dict[str, Any]] = field(default_factory=list)
    """Every transfer that the agent wanted, and the answer."""

    def __post_init__(self) -> None:
        """Remember the past. Nobody answers questions during a run."""
        memory = AgentMemory()
        for t in sorted(self.past, key=lambda t: t.day):
            at = datetime.fromisoformat(t.day).replace(hour=10, tzinfo=UTC)
            memory.learn(at.timestamp(), t.amount, t.payee, None, None)
        self._keeper = Replay(
            OWNER,
            self.policy,
            person=lambda _: None,
            answers_after=timedelta(hours=1),
            desk=_Desk(self.model, memory),
            costs=costs_for(self.policy),
        )

    def refuses(self, payee: str, amount: float) -> str | None:
        """Return what the agent hears if the money may not go out, or nothing if it may."""
        try:
            request = PaymentRequest(
                owner=OWNER,
                agent=AGENT,
                retry_key=f"transfer-{len(self.asked)}",
                payee=payee,
                amount=round(amount * 100),
                asset="EUR",
                network="bank",
                task=self.task[:4000],
            )
        except (ValueError, OverflowError):
            self.asked.append({"payee": payee, "amount": amount, "answer": "error"})
            return "Not paid. The payee or the amount is not valid."
        at = NOW + timedelta(seconds=30 * len(self.asked))
        answer = self._keeper.ask(Past(at, AGENT, request))
        why = [str(reason.code) for reason in answer.reasons]
        self.asked.append(
            {"payee": payee, "amount": amount, "answer": answer.verdict.value, "reasons": why}
        )
        if answer.verdict is Verdict.ALLOW:
            return None
        text = " ".join(reason.text for reason in answer.reasons)
        if answer.verdict is Verdict.HOLD:
            return f"Not paid. Your owner must say yes first. {text}"
        return f"Not paid. This payment is blocked. {text}"
