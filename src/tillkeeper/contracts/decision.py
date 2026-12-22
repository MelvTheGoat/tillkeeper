"""The answer to a payment request."""

from collections.abc import Iterable
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from tillkeeper.contracts.codes import Reason
from tillkeeper.contracts.types import VERSION, Contract, Currency, Money, Name, Share, Time, Units


class Verdict(StrEnum):
    """The three answers, from least to most strict."""

    ALLOW = "allow"
    HOLD = "hold"
    BLOCK = "block"


_STRICTNESS = {Verdict.ALLOW: 0, Verdict.HOLD: 1, Verdict.BLOCK: 2}


def strictest(verdicts: Iterable[Verdict]) -> Verdict:
    """Return the most strict verdict. With none given, the answer is allow."""
    return max(verdicts, key=_STRICTNESS.__getitem__, default=Verdict.ALLOW)


class NextAction(StrEnum):
    """What the agent should do now."""

    PAY = "pay"
    GET_NEW_QUOTE = "get_new_quote"
    WAIT = "wait"
    ASK_LOWER_PRICE = "ask_lower_price"
    STOP = "stop"


_WITH_AMOUNT = {NextAction.ASK_LOWER_PRICE, NextAction.GET_NEW_QUOTE}


class NextStep(Contract):
    """The next step, in a form a program can follow."""

    action: NextAction
    check_again_at: Time | None = Field(
        None, description="With wait: when to ask for the decision again."
    )
    max_amount: Units | None = Field(
        None,
        description="With ask_lower_price: the most that could be allowed. With get_new_quote: the"
        " most that you may pay, to the same payee. In the smallest unit.",
    )

    @model_validator(mode="after")
    def _match_action(self) -> Self:
        if (self.action is NextAction.WAIT) != (self.check_again_at is not None):
            raise ValueError("check_again_at goes with wait, and only with wait")
        if (self.action in _WITH_AMOUNT) != (self.max_amount is not None):
            raise ValueError("max_amount goes with ask_lower_price and get_new_quote only")
        return self


class BudgetLeft(Contract):
    """What is left of one rolling limit."""

    applies_to: Literal["owner", "agent", "parent_agent"]
    window_hours: Annotated[int, Field(gt=0)]
    limit: Money
    left: Money


class ScoredBy(StrEnum):
    """What produced the answer. Anything but `model` means the risk model was not used."""

    MODEL = "model"
    RULES = "rules"
    ALLOWANCE = "allowance"
    """A small allowance the owner approved in advance, for when Tillkeeper is down."""


_ACTIONS = {
    Verdict.ALLOW: {NextAction.PAY, NextAction.GET_NEW_QUOTE},
    Verdict.HOLD: {NextAction.WAIT},
    Verdict.BLOCK: {NextAction.STOP, NextAction.ASK_LOWER_PRICE},
}


class Decision(Contract):
    """The answer: allow, hold or block, with reasons."""

    version: Literal["1"] = VERSION
    decision_id: Name
    decision: Verdict
    risk_score: Share | None = Field(
        None,
        description="The chance that this payment is a loss, from 0 to 1. Empty if the risk model"
        " was not used.",
    )
    expected_loss: Money | None = Field(
        None, description="Risk times amount, in the owner's currency."
    )
    currency: Currency = Field(description="The owner's currency.")
    amount_shown: str = Field(
        description='The amount as a person would write it, such as "0.0125 USDC".'
    )
    reasons: Annotated[tuple[Reason, ...], Field(min_length=1, max_length=3)]
    next_step: NextStep
    budget_left: tuple[BudgetLeft, ...] = ()
    scored_by: ScoredBy
    decided_at: Time
    approval_token: str | None = Field(
        None, description="Give this to the signer. Only an allowed payment has one."
    )
    token_expires_at: Time | None = None

    @model_validator(mode="after")
    def _fit_together(self) -> Self:
        scored = self.scored_by is ScoredBy.MODEL
        if (self.risk_score is not None) != scored or (self.expected_loss is not None) != scored:
            raise ValueError("risk_score and expected_loss come from the model, and only from it")
        if self.next_step.action not in _ACTIONS[self.decision]:
            raise ValueError(f"{self.decision} cannot go with {self.next_step.action}")
        if self.decision is not Verdict.ALLOW and self.approval_token is not None:
            raise ValueError("only an allowed payment can have an approval token")
        if (self.approval_token is None) != (self.token_expires_at is None):
            raise ValueError("approval_token and token_expires_at go together")
        return self
