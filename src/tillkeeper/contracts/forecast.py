"""What will probably be spent, what is known about a payee, and warnings for the owner."""

from datetime import date
from enum import StrEnum
from typing import Annotated, Any

from pydantic import Field

from tillkeeper.contracts.decision import BudgetLeft
from tillkeeper.contracts.types import Contract, Currency, Money, Name, Share, Time


class SpendRange(Contract):
    """In 8 of 10 cases the spending lands between `low` and `high`."""

    low: Money
    middle: Money
    high: Money


class BudgetForecast(BudgetLeft):
    """How likely one rolling limit is to run out."""

    agent: Name | None = Field(description="Whose limit it is. Empty for all agents together.")
    chance_next_hour: Share
    chance_next_day: Share
    chance_next_30_days: Share
    likely_at: Time | None = Field(
        None,
        description="When the budget has run out in half of the possible futures. Empty if that is"
        " more than 30 days away.",
    )


class SpendForecast(Contract):
    """What an agent and its sub-agents will probably spend. An estimate, not a promise."""

    agent: Name
    currency: Currency
    made_at: Time
    own_days: Annotated[int, Field(ge=0)] = Field(
        description="Whole days of this agent's own past that the forecast is based on."
    )
    borrowed_days: Annotated[int, Field(ge=0)] = Field(
        description="Days that were filled with the rhythm of the owner's other agents."
    )
    next_hour: SpendRange | None = Field(
        None, description="Empty if there is too little to go on, like all ranges here."
    )
    next_day: SpendRange | None = None
    next_30_days: SpendRange | None = None
    budgets: tuple[BudgetForecast, ...] = ()


class PayeeView(Contract):
    """What Tillkeeper knows about a payee. Nothing here comes from the payee itself."""

    payee: str
    trust: Annotated[int, Field(ge=0, le=100)] = Field(
        description="From 0 to 100. A payee that we know nothing about gets 33. A high score does"
        " not mean that a payment is allowed: always call check_payment."
    )
    because: tuple[str, ...] = Field(description="What the score is based on, in plain English.")
    blocked: bool = Field(
        description="True if the owner or the sanctions list stops payments to it."
    )
    paid_by_you: Annotated[int, Field(ge=0)] = Field(
        description="Payments that this agent made to it. For a person: all agents of the owner."
    )
    complaints: Annotated[int, Field(ge=0)] = Field(
        description="Times that an agent of the owner said that nothing came, or something worse."
    )
    first_seen: Time | None = Field(None, description="When the public blockchain first shows it.")
    facts_from: date | None = Field(
        None, description="The day of the public facts. Empty if there are none."
    )


class WarningKind(StrEnum):
    """What a warning is about."""

    BUDGET = "budget"
    """A budget will probably run out in the next 24 hours."""
    SLOW_DRAIN = "slow_drain"
    """An agent has been spending more than usual for days."""


class OwnerWarning(Contract):
    """Something the owner should look at. A warning never stops a payment."""

    warning_id: Name
    kind: WarningKind
    agent: Name | None = Field(None, description="Empty if it is about all agents together.")
    text: str
    data: dict[str, Any] = Field(description="The numbers behind the text.")
    at: Time
