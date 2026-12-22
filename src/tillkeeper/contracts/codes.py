"""Reason codes and their plain English.

A reason is built from a fixed sentence and numbers. It can never carry text from an agent, a
seller or a web page, so a reason cannot be used to trick the agent that reads it.
"""

from datetime import timedelta
from decimal import Decimal
from enum import StrEnum

from tillkeeper.contracts.types import Contract


class ReasonCode(StrEnum):
    """Why a payment got its answer. Codes never change their meaning."""

    # Good signs, all observed or signed.
    WITHIN_LIMITS = "within_limits"
    KNOWN_PAYEE = "known_payee"
    MANDATE_MATCHES = "mandate_matches"

    # Exact rules.
    PAYEE_BLOCKED = "payee_blocked"
    PAYEE_NOT_ON_LIST = "payee_not_on_list"
    PAYEE_SANCTIONED = "payee_sanctioned"
    SANCTIONS_UNKNOWN = "sanctions_unknown"
    ASSET_NOT_ALLOWED = "asset_not_allowed"
    OFFER_EXPIRED = "offer_expired"
    DUPLICATE_PAYMENT = "duplicate_payment"
    IDENTITY_MISMATCH = "identity_mismatch"
    MANDATE_INVALID = "mandate_invalid"
    MANDATE_MISMATCH = "mandate_mismatch"
    MANDATE_USED_UP = "mandate_used_up"
    MANDATE_MISSING = "mandate_missing"
    SECRET_IN_PAYMENT = "secret_in_payment"  # noqa: S105 - a code, not a secret
    OVER_PAYMENT_LIMIT = "over_payment_limit"
    OVER_BUDGET = "over_budget"
    NEEDS_APPROVAL = "needs_approval"
    NEW_PAYEES_LIMIT = "new_payees_limit"
    AGENT_STOPPED = "agent_stopped"
    PAYEE_STOPPED = "payee_stopped"
    ALL_STOPPED = "all_stopped"

    # Risk signals.
    NEW_PAYEE = "new_payee"
    NEVER_PAID = "never_paid"
    MANY_NEW_PAYEES = "many_new_payees"
    PAYEE_CHANGED = "payee_changed"
    PAYEE_LOOKALIKE = "payee_lookalike"
    PAYEE_FROM_WEB_PAGE = "payee_from_web_page"
    PAYEE_FROM_TOOL = "payee_from_tool"
    PAYEE_FEW_PAYERS = "payee_few_payers"
    PAYEES_LINKED = "payees_linked"
    PRICE_ABOVE_QUOTE = "price_above_quote"
    EXPECTED_FREE = "expected_free"
    PRICE_ABOVE_USUAL = "price_above_usual"
    PRICE_CREEPING = "price_creeping"
    UNUSUAL_AMOUNT = "unusual_amount"
    UNUSUAL_SPENDING = "unusual_spending"
    SLOW_DRAIN = "slow_drain"
    SPLIT_PAYMENT = "split_payment"
    PAYMENT_LOOP = "payment_loop"
    UNUSUAL_SPEED = "unusual_speed"
    UNUSUAL_TIME = "unusual_time"
    NEW_PLACE = "new_place"
    OFF_TASK = "off_task"
    POOR_DELIVERY = "poor_delivery"
    MODEL_RISK = "model_risk"

    # How the answer was reached.
    MODEL_UNAVAILABLE = "model_unavailable"
    RANDOM_REVIEW = "random_review"
    APPROVED_BY_PERSON = "approved_by_person"
    REFUSED_BY_PERSON = "refused_by_person"
    NO_ANSWER = "no_answer"
    NOT_COLLECTED = "not_collected"
    CLEARED_BY_PERSON = "cleared_by_person"
    PAYEE_REFUSED = "payee_refused"
    AGENT_REFUSED = "agent_refused"
    FROM_ALLOWANCE = "from_allowance"


Value = int | float | Decimal | timedelta

SENTENCES: dict[ReasonCode, str] = {
    ReasonCode.WITHIN_LIMITS: "This payment is inside every limit.",
    ReasonCode.KNOWN_PAYEE: "This agent has paid this payee {count} times before.",
    ReasonCode.MANDATE_MATCHES: "A signed mandate covers this payment.",
    ReasonCode.PAYEE_BLOCKED: "The owner has blocked this payee.",
    ReasonCode.PAYEE_NOT_ON_LIST: "This payee is not on the owner's list of allowed payees.",
    ReasonCode.PAYEE_SANCTIONED: "This payee is on the US sanctions list.",
    ReasonCode.SANCTIONS_UNKNOWN: "The US sanctions list is missing or too old to check the payee.",
    ReasonCode.ASSET_NOT_ALLOWED: "The owner does not allow this token, currency or network.",
    ReasonCode.OFFER_EXPIRED: "The seller's offer has expired.",
    ReasonCode.DUPLICATE_PAYMENT: "The same payment was made {ago} ago.",
    ReasonCode.IDENTITY_MISMATCH: "The request names a different agent from the one logged in.",
    ReasonCode.MANDATE_INVALID: "The mandate has expired, or nobody that the owner trusts has"
    " signed it.",
    ReasonCode.MANDATE_MISMATCH: "The payment does not match the signed mandate.",
    ReasonCode.MANDATE_USED_UP: "The mandate was used before, or its own limits are used up.",
    ReasonCode.MANDATE_MISSING: "The owner wants a signed mandate for every payment.",
    ReasonCode.SECRET_IN_PAYMENT: "The payment contains something that looks like a secret or"
    " personal data.",
    ReasonCode.OVER_PAYMENT_LIMIT: "The amount is over the limit of {limit} for one payment.",
    ReasonCode.OVER_BUDGET: "This would go over the budget of {limit} for {window}.",
    ReasonCode.NEEDS_APPROVAL: "The owner wants to approve payments above {limit}.",
    ReasonCode.NEW_PAYEES_LIMIT: "Agents may spend {limit} a day on payees that nobody has"
    " approved. This payment would go over that.",
    ReasonCode.AGENT_STOPPED: "The owner has stopped this agent.",
    ReasonCode.PAYEE_STOPPED: "The owner has stopped payments to this payee.",
    ReasonCode.ALL_STOPPED: "The owner has stopped all payments.",
    ReasonCode.NEW_PAYEE: "This payee was first seen {ago} ago.",
    ReasonCode.NEVER_PAID: "This agent has never paid this payee before.",
    ReasonCode.MANY_NEW_PAYEES: "The agent paid {count} payees for the first time in {window}.",
    ReasonCode.PAYEE_CHANGED: "This seller used a different payee before.",
    ReasonCode.PAYEE_LOOKALIKE: "This payee looks almost the same as one the agent paid before.",
    ReasonCode.PAYEE_FROM_WEB_PAGE: "The payee came from a web page.",
    ReasonCode.PAYEE_FROM_TOOL: "The payee came from a tool result.",
    ReasonCode.PAYEE_FEW_PAYERS: "Only {count} different payers have used this payee.",
    ReasonCode.PAYEES_LINKED: "{count} new payees in {window} seem to belong together.",
    ReasonCode.PRICE_ABOVE_QUOTE: "Price is {ratio} times the quote.",
    ReasonCode.EXPECTED_FREE: "The agent expected this to be free.",
    ReasonCode.PRICE_ABOVE_USUAL: "Price is {ratio} times the usual price.",
    ReasonCode.PRICE_CREEPING: "The price has gone up in small steps, by {percent}% in total.",
    ReasonCode.UNUSUAL_AMOUNT: "The amount is {ratio} times what this agent usually pays.",
    ReasonCode.UNUSUAL_SPENDING: "The agent has spent {ratio} times its usual day today.",
    ReasonCode.SLOW_DRAIN: "Small payments have added up to more than usual over {window}.",
    ReasonCode.SPLIT_PAYMENT: "{count} payments just under a limit were made in {window}.",
    ReasonCode.PAYMENT_LOOP: "The agent has made this same payment {count} times in {window}.",
    ReasonCode.UNUSUAL_SPEED: "The agent is paying {ratio} times faster than usual.",
    ReasonCode.UNUSUAL_TIME: "The agent does not usually pay at this time of day.",
    ReasonCode.NEW_PLACE: "The request comes from a place that this agent has not used before.",
    ReasonCode.OFF_TASK: "The payment does not seem to fit the task.",
    ReasonCode.POOR_DELIVERY: "This payee failed to deliver in {percent}% of past payments.",
    ReasonCode.MODEL_RISK: "The risk model finds this payment unusual.",
    ReasonCode.MODEL_UNAVAILABLE: "The risk model was not available. Only fixed rules were used.",
    ReasonCode.RANDOM_REVIEW: "This payment was picked at random for a routine check.",
    ReasonCode.APPROVED_BY_PERSON: "A person approved this payment.",
    ReasonCode.REFUSED_BY_PERSON: "A person refused this payment.",
    ReasonCode.NO_ANSWER: "Nobody answered in time, so the payment was not made.",
    ReasonCode.NOT_COLLECTED: "A person said yes, but the agent did not come back in time.",
    ReasonCode.CLEARED_BY_PERSON: "A person said yes to payments like this in the last 24 hours.",
    ReasonCode.PAYEE_REFUSED: "A person said no to this payee in the last 24 hours.",
    ReasonCode.AGENT_REFUSED: "A person said no to unusual payments by this agent in the last"
    " 24 hours.",
    ReasonCode.FROM_ALLOWANCE: "Tillkeeper could not be reached, so this came from the owner's"
    " allowance for known payees.",
}

_STEPS = ((86400, "day"), (3600, "hour"), (60, "minute"), (1, "second"))


def show_time(length: timedelta) -> str:
    """Write a length of time in its largest whole unit, such as "3 minutes"."""
    seconds = max(0, int(length.total_seconds()))
    size, unit = next(((s, u) for s, u in _STEPS if seconds >= s), _STEPS[-1])
    count = seconds // size
    return f"{count} {unit}" if count == 1 else f"{count} {unit}s"


def _show(value: Value) -> str:
    if isinstance(value, timedelta):
        return show_time(value)
    if isinstance(value, float):
        return f"{value:.1f}"
    if isinstance(value, Decimal):
        return f"{value:f}"
    return str(int(value))


class Reason(Contract):
    """One reason, as a fixed code and as a sentence."""

    code: ReasonCode
    text: str


def make_reason(code: ReasonCode, **values: Value) -> Reason:
    """Fill in the sentence for a code. Only numbers and lengths of time are accepted."""
    for name, value in values.items():
        if not isinstance(value, int | float | Decimal | timedelta):
            raise TypeError(f"{name} must be a number or a length of time, not text")
    return Reason(
        code=code, text=SENTENCES[code].format(**{k: _show(v) for k, v in values.items()})
    )
