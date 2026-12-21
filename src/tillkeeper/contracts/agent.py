"""What an agent can read about itself, and what it can report."""

from enum import StrEnum

from tillkeeper.contracts.decision import BudgetLeft
from tillkeeper.contracts.types import Contract, Currency, Money, Name


class Me(Contract):
    """The agent that a key belongs to, and its owner."""

    owner: Name
    agent: Name


class Budget(Contract):
    """An agent's budget."""

    agent: Name
    currency: Currency
    per_payment: Money | None
    lines: tuple[BudgetLeft, ...]
    most_it_could_lose_in_24_hours: Money
    """If the agent were fully hijacked, counting money already set aside."""


class OutcomeKind(StrEnum):
    """What happened after a payment."""

    DELIVERED = "delivered"
    NOT_DELIVERED = "not_delivered"
    WORSE_THAN_AGREED = "worse_than_agreed"
    REFUNDED = "refunded"
    PAYMENT_FAILED = "payment_failed"


class OutcomeBody(Contract):
    """The agent's report on a payment.

    Tillkeeper records it and learns from it. It does not free any budget, because a tricked agent
    could report a false failure.
    """

    outcome: OutcomeKind
