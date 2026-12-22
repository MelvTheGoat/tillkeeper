"""Turn a score into the three main reasons, in plain English.

Each reason belongs to a few of the model's numbers. The ones that raised the score most come
first, and a reason is given only if its sentence is true for this payment.
"""

import math
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

from tillkeeper.contracts import PayeeSource, PaymentRequest, Reason
from tillkeeper.contracts.codes import ReasonCode, Value, make_reason
from tillkeeper.risk.features import NAMES
from tillkeeper.risk.memory import AgentMemory, Around

MOST = 3
YOUNG = 30 * 86400
"""A payee that the public chain first showed longer ago than this is not called new."""
type Values = dict[str, Value]


@dataclass(frozen=True, slots=True)
class Seen:
    """Everything that a sentence may need."""

    request: PaymentRequest
    memory: AgentMemory
    around: Around
    row: Sequence[float]

    def __getitem__(self, name: str) -> float:
        """Return one of the model's numbers."""
        return self.row[NAMES.index(name)]

    def count(self, name: str) -> int:
        """Turn a number that was written as a logarithm back into a count."""
        value = self[name]
        return 0 if math.isnan(value) else round(math.expm1(value))

    def times(self, name: str) -> float:
        """Turn a logarithm of a ratio back into a ratio."""
        value = self[name]
        return 0.0 if math.isnan(value) else math.exp(value)


@dataclass(frozen=True, slots=True)
class _Cause:
    code: ReasonCode
    names: tuple[str, ...]
    values: Callable[[Seen], Values | None]
    """The numbers in the sentence, or nothing if the sentence is not true."""


def _if(test: bool, **values: Value) -> Values | None:
    return values if test else None


def _age(seen: Seen) -> Values | None:
    first = seen.around.payee.first_seen
    if first is None:
        return None
    ago = max(0.0, seen.around.at - first)
    return _if(ago < YOUNG, ago=timedelta(seconds=ago))


def _never_paid(seen: Seen) -> Values | None:
    return _if(seen.request.payee not in seen.memory.payees and _age(seen) is None)


def _usual_price(seen: Seen) -> Values | None:
    ratio = max(seen.times("over_last_price"), seen.times("over_others_price"))
    return _if(ratio > 1.05, ratio=ratio)


def _today(name: str) -> Callable[[Seen], Values | None]:
    """Compare today with the usual day."""

    def values(seen: Seen) -> Values | None:
        habit = getattr(seen.memory, name)
        if not habit.weight:
            return None
        day, count, spend = seen.memory.today
        same = day == int(seen.around.at // 86400)
        so_far = (count + 1 if same else 1) if name == "day_count" else spend * same
        now = so_far if name == "day_count" else so_far + seen.around.usd
        ratio = now / math.exp(habit.mean)
        return _if(ratio >= 1.5, ratio=ratio)

    return values


def _usual_amount(seen: Seen) -> Values | None:
    if not seen.memory.count:
        return None
    ratio = seen.around.usd / math.exp(seen.memory.amount.mean)
    return _if(ratio >= 1.5, ratio=ratio)


def _poor(seen: Seen) -> Values | None:
    known = seen.memory.payees.get(seen.request.payee)
    if known is None or not known.bad:
        return None
    return {"percent": min(100.0, 100 * known.bad / known.count)}


def _count(
    name: str, least: int, window: timedelta | None = None, *, this_one: int = 0
) -> Callable[[Seen], Values | None]:
    def values(seen: Seen) -> Values | None:
        found = seen.count(name) + this_one
        if found < least:
            return None
        return {"count": found} | ({} if window is None else {"window": window})

    return values


HOUR = timedelta(hours=1)
DAY = timedelta(days=1)

CAUSES = (
    _Cause(
        ReasonCode.PAYEE_LOOKALIKE,
        ("payee_lookalike", "site_lookalike"),
        lambda s: _if(s["payee_lookalike"] == 1 or s["site_lookalike"] == 1),
    ),
    _Cause(
        ReasonCode.PAYEE_CHANGED,
        ("site_payee_changed", "site_payees"),
        lambda s: _if(s["site_payee_changed"] == 1),
    ),
    _Cause(ReasonCode.NEW_PAYEE, ("payee_age", "payee_count", "payee_known_for"), _age),
    _Cause(
        ReasonCode.NEVER_PAID,
        ("payee_count", "payee_known_for", "owner_count", "site_is_new"),
        _never_paid,
    ),
    _Cause(
        ReasonCode.PAYEE_FEW_PAYERS,
        ("payee_others", "payee_payers", "payee_repeat_share"),
        lambda s: _if(s.around.payee.others in (0, 1, 2), count=(s.around.payee.others or 0) + 1),
    ),
    _Cause(
        ReasonCode.PAYEE_FROM_WEB_PAGE,
        ("source_outside",),
        lambda s: _if(s.request.payee_source is PayeeSource.WEB_PAGE),
    ),
    _Cause(
        ReasonCode.PAYEE_FROM_TOOL,
        ("source_outside",),
        lambda s: _if(s.request.payee_source is PayeeSource.TOOL_RESULT),
    ),
    _Cause(
        ReasonCode.PAYEES_LINKED,
        ("payees_linked",),
        lambda s: _if(
            s.around.payee.linked >= 2, count=s.around.payee.linked + 1, window=timedelta(days=7)
        ),
    ),
    _Cause(
        ReasonCode.MANY_NEW_PAYEES,
        ("new_payees_today", "new_payee_spend"),
        _count("new_payees_today", 3, DAY),
    ),
    _Cause(
        ReasonCode.PRICE_ABOVE_QUOTE,
        ("over_quote", "quote_distance"),
        lambda s: _if(
            s.request.quoted_amount != 0 and s.times("over_quote") > 1.005,
            ratio=s.times("over_quote"),
        ),
    ),
    _Cause(
        ReasonCode.EXPECTED_FREE,
        ("over_quote", "quote_distance"),
        lambda s: _if(s.request.quoted_amount == 0),
    ),
    _Cause(
        ReasonCode.PRICE_ABOVE_USUAL,
        ("over_last_price", "over_others_price", "price_distance"),
        _usual_price,
    ),
    _Cause(
        ReasonCode.PRICE_CREEPING,
        ("price_rises", "over_lowest_price"),
        lambda s: _if(
            s["price_rises"] >= 2 and s.times("over_lowest_price") > 1.02,
            percent=100 * (s.times("over_lowest_price") - 1),
        ),
    ),
    _Cause(
        ReasonCode.UNUSUAL_AMOUNT,
        ("amount", "amount_distance", "over_largest", "share_of_approval_limit"),
        _usual_amount,
    ),
    _Cause(
        ReasonCode.SPLIT_PAYMENT,
        ("near_limit_in_an_hour", "payee_hour_over_limit", "hour_over_largest"),
        _count("near_limit_in_an_hour", 2, HOUR),
    ),
    _Cause(
        ReasonCode.PAYMENT_LOOP,
        ("same_in_ten_minutes", "same_in_an_hour"),
        _count("same_in_an_hour", 3, HOUR, this_one=1),
    ),
    _Cause(
        ReasonCode.UNUSUAL_SPEED,
        ("last_minute", "last_ten_minutes", "last_hour", "gap_distance", "day_count_distance"),
        _today("day_count"),
    ),
    _Cause(ReasonCode.UNUSUAL_SPENDING, ("day_spend_distance",), _today("day_spend")),
    _Cause(ReasonCode.UNUSUAL_TIME, ("hour_share",), lambda s: _if(s["hour_share"] < 0.5)),
    _Cause(
        ReasonCode.NEW_PLACE,
        ("place_share",),
        lambda s: _if(s.around.place is not None and s.around.place not in s.memory.places),
    ),
    _Cause(ReasonCode.OFF_TASK, ("task_match",), lambda s: _if(s["task_match"] == 0)),
    _Cause(ReasonCode.POOR_DELIVERY, ("bad_share",), _poor),
)


def _true_causes(seen: Seen, parts: Sequence[float]) -> Iterator[tuple[float, Reason]]:
    for cause in CAUSES:
        raised = sum(parts[NAMES.index(name)] for name in cause.names)
        if raised > 0 and (values := cause.values(seen)) is not None:
            yield raised, make_reason(cause.code, **values)


def explain(
    request: PaymentRequest,
    memory: AgentMemory,
    around: Around,
    row: Sequence[float],
    parts: Sequence[float],
) -> tuple[Reason, ...]:
    """Return up to three reasons, the strongest first."""
    found = sorted(
        _true_causes(Seen(request, memory, around, row), parts), key=lambda x: x[0], reverse=True
    )
    reasons = tuple(reason for _, reason in found[:MOST])
    return reasons or (make_reason(ReasonCode.MODEL_RISK),)


class Covers(StrEnum):
    """What a reason is about, and what a person's answer counts for."""

    PAYMENT = "payment"
    PAYEE = "payee"
    AGENT = "agent"
    NEW_PAYEE = "new_payee"
    """If the payee is approved from now on, for all agents of this owner."""


_ABOUT_THE_AGENT = frozenset(
    {
        ReasonCode.UNUSUAL_SPENDING,
        ReasonCode.UNUSUAL_SPEED,
        ReasonCode.UNUSUAL_TIME,
        ReasonCode.NEW_PLACE,
        ReasonCode.MANY_NEW_PAYEES,
        ReasonCode.PAYEES_LINKED,
    }
)


def what_it_points_at(reasons: Sequence[Reason]) -> Covers:
    """Say if the strongest reason is about the agent as a whole, or about one payee."""
    about_agent = bool(reasons) and reasons[0].code in _ABOUT_THE_AGENT
    return Covers.AGENT if about_agent else Covers.PAYEE
