"""The numbers that a risk model looks at.

None of them uses what an address or an ID looks like by itself, or the exact words of an agent.
A missing fact is "not a number", which the model treats as unknown.
"""

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache

from tillkeeper.contracts import PayeeSource, PaymentRequest
from tillkeeper.risk.memory import DAY, HOUR, AgentMemory, Around, Recent, offer_of, over_quote

UNKNOWN = math.nan
FEWEST_OWNERS = 3
"""We compare with what others pay only if at least this many other owners bought the offer."""
OUTSIDE = (PayeeSource.TOOL_RESULT, PayeeSource.WEB_PAGE)


@dataclass(frozen=True, slots=True)
class Feature:
    """One number. `direction` is 1 if more of it may never lower the risk, -1 if the other way."""

    name: str
    says: str
    direction: int = 0


FEATURES = (
    Feature("amount", "The amount, as a logarithm"),
    Feature("amount_distance", "How far the amount is from what the agent usually pays"),
    Feature("over_largest", "The amount against the largest payment before"),
    Feature("share_of_approval_limit", "The amount against the limit that needs a person"),
    Feature("over_last_price", "The price against the last price of the same offer", 1),
    Feature("over_lowest_price", "The price against its lowest price so far", 1),
    Feature("price_rises", "Price rises in a row", 1),
    Feature("offer_count", "Times that the agent bought this offer"),
    Feature("over_others_price", "The price against what other owners pay", 1),
    Feature("price_distance", "How unusual the price is for this offer", 1),
    Feature("over_quote", "The price against the quote", 1),
    Feature("quote_distance", "How unusual the gap to the quote is for this agent", 1),
    Feature("payee_count", "Times that the agent paid this payee", -1),
    Feature("payee_known_for", "Time since the agent first paid this payee"),
    Feature("owner_count", "Times that the owner's other agents paid this payee", -1),
    Feature("payee_others", "Other owners that paid this payee", -1),
    Feature("payee_age", "Time since the payee first appeared on the public chain", -1),
    Feature("payee_payers", "New payers of the payee each day"),
    Feature("payee_repeat_share", "Share of the payee's payers that came back", -1),
    Feature("payees_linked", "New payees with money from the same wallet", 1),
    Feature("bad_share", "Share of payments to this payee that went wrong", 1),
    Feature("site_is_new", "The agent never bought from this site"),
    Feature("site_payee_changed", "A known site asks for a payee that the agent never paid", 1),
    Feature("site_payees", "Different payees that this site has used"),
    Feature("payee_lookalike", "The address looks like a known one, but is another", 1),
    Feature("site_lookalike", "The site's name is one letter away from a known one", 1),
    Feature("source_outside", "The agent says that the payee came from a tool or a web page", 1),
    Feature("source_wrong", "The agent says that it knows the payee, but nobody paid it", 1),
    Feature("last_minute", "Payments in the last minute"),
    Feature("last_ten_minutes", "Payments in the last ten minutes"),
    Feature("last_hour", "Payments in the last hour"),
    Feature("hour_over_largest", "Spending in the last hour against the largest payment before", 1),
    Feature("payee_hour_over_limit", "The last hour's money to this payee against the limit", 1),
    Feature("gap_distance", "How the pause before this payment compares with the usual one"),
    Feature("day_count_distance", "Payments today against the usual day"),
    Feature("day_spend_distance", "Spending today against the usual day"),
    Feature("same_in_ten_minutes", "The same payment in the last ten minutes", 1),
    Feature("same_in_an_hour", "The same payment in the last hour", 1),
    Feature("near_limit_in_an_hour", "Payments just below the approval limit in the last hour", 1),
    Feature("new_payees_today", "New payees in the last 24 hours", 1),
    Feature("new_payee_spend", "Share of the last 24 hours' money that went to new payees"),
    Feature("hour_share", "How often the agent pays at this hour of the day"),
    Feature("place_share", "How often the agent pays from this place", -1),
    Feature("agent_count", "Payments that the agent made before"),
    Feature("task_match", "Words that the task and the seller share", -1),
)
NAMES = tuple(f.name for f in FEATURES)

NO_CLAIMS = {
    "task": None,
    "resource": None,
    "quoted_amount": None,
    "payee_name": None,
    "payee_source": PayeeSource.UNKNOWN,
    "note": None,
}
_WORD = re.compile(r"[a-z]{3,}")
_PLAIN = frozenset({"api", "www", "com", "the", "and", "for", "http", "https", "net", "org", "dev"})


@lru_cache(maxsize=4096)
def _stems(text: str) -> frozenset[str]:
    """Return the first letters of each word, so that "maps" and "mapping" are alike."""
    return frozenset(w[:4] for w in _WORD.findall(text.lower()) if w not in _PLAIN)


def _ratio(value: float, other: float | None) -> float:
    return math.log(value / other) if other else UNKNOWN


def _more(value: float | None) -> float:
    return UNKNOWN if value is None else math.log1p(max(0.0, value))


def _lookalike(payee: str, known: Iterable[str]) -> bool:
    """Say if an unknown address starts and ends like a known one. People check only the ends."""
    start, end = payee[:6], payee[-4:]
    return any(k.endswith(end) and k.startswith(start) and k != payee for k in known)


def one_letter_apart(a: str, b: str) -> bool:
    """Say if two different names become the same by changing, adding or removing one letter."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    first = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), len(a))
    return a[first:] == b[first + 1 :] or a[first + 1 :] == b[first + 1 :]


def without_claims(request: PaymentRequest) -> PaymentRequest:
    """Take out everything that is only the word of an agent, a seller or a web page.

    What stays is what will really happen: who pays whom, how much, and with what.
    """
    return request.model_copy(update=NO_CLAIMS)


def read_features(request: PaymentRequest, memory: AgentMemory, around: Around) -> list[float]:
    """Return the numbers for one request, in the order of `FEATURES`."""
    at, usd = around.at, around.usd
    site, offer = offer_of(request.resource)
    payee = memory.payees.get(request.payee)
    old_offer = memory.offers.get(offer) if offer else None
    old_site = memory.sites.get(site) if site else None
    facts, price = around.payee, around.price
    recent = [r for r in memory.recent if r.at > at - DAY]
    hour = [r for r in recent if r.at > at - HOUR]
    ten = [r for r in hour if r.at > at - 600]

    def same(r: Recent) -> bool:
        alike = r.payee == request.payee and abs(r.usd / usd - 1) < 0.001
        return alike and (offer is None or r.offer == offer)

    limit = around.approval_limit
    new = payee is None
    today, spent = _today(memory, at)
    count, spend = today + 1, spent + usd
    day_money = sum(r.usd for r in recent) + usd
    new_money = sum(r.usd for r in recent if r.new_payee) + usd * new
    source, over = request.payee_source, over_quote(request)
    return [
        math.log(usd),
        memory.amount.distance(math.log(usd), 0.7),
        _ratio(usd, memory.largest),
        usd / limit if limit else UNKNOWN,
        _ratio(usd, old_offer.last_price if old_offer else None),
        _ratio(usd, old_offer.lowest if old_offer else None),
        old_offer.rises if old_offer else UNKNOWN,
        _more(old_offer.count if old_offer else 0),
        _ratio(usd, price.middle) if price.owners >= FEWEST_OWNERS else UNKNOWN,
        old_offer.habit().distance(math.log(usd), 0.05, 2) if old_offer else UNKNOWN,
        UNKNOWN if over is None else over,
        UNKNOWN if over is None else memory.over_quote.distance(over, 0.05),
        _more(payee.count if payee else 0),
        _more(at - payee.first_at if payee else None),
        _more(facts.owner_count),
        _more(facts.others),
        _more(None if facts.first_seen is None else at - facts.first_seen),
        _more(facts.payers_per_day),
        UNKNOWN if facts.repeat_share is None else facts.repeat_share,
        float(facts.linked),
        (payee.bad + 0.1) / (payee.count + 2) if payee else UNKNOWN,
        UNKNOWN if site is None else float(old_site is None),
        float(new and old_site is not None),
        _more(old_site.payees if old_site else None),
        float(new and _lookalike(request.payee, memory.payees)),
        float(
            site is not None
            and old_site is None
            and any(one_letter_apart(site, known) for known in memory.sites)
        ),
        UNKNOWN if source is PayeeSource.UNKNOWN else float(source in OUTSIDE),
        float(source is PayeeSource.KNOWN_LIST and new and not facts.owner_count),
        _more(sum(r.at > at - 60 for r in ten)),
        _more(len(ten)),
        _more(len(hour)),
        _ratio(sum(r.usd for r in hour) + usd, memory.largest),
        _ratio(sum(r.usd for r in hour if r.payee == request.payee) + usd, limit),
        memory.gap.distance(math.log1p(max(0.0, at - memory.last_at)), 1.5)
        if memory.count
        else UNKNOWN,
        memory.day_count.distance(math.log(count), 1.0),
        memory.day_spend.distance(math.log(spend), 1.0),
        _more(sum(map(same, ten))),
        _more(sum(map(same, hour))),
        _more(sum(r.usd > 0.5 * limit for r in hour)) if limit else UNKNOWN,
        _more(sum(r.new_payee for r in recent) + new),
        new_money / day_money,
        _hour_share(memory, at),
        _place_share(memory, around.place),
        _more(memory.count),
        _task_match(request, site),
    ]


def _today(memory: AgentMemory, at: float) -> tuple[int, float]:
    day, count, spend = memory.today
    return (count, spend) if day == int(at // DAY) else (0, 0.0)


def _hour_share(memory: AgentMemory, at: float) -> float:
    """1 is normal for a random hour. The hours next to it count too."""
    hour = int(at % DAY // HOUR)
    near = sum(memory.hours[(hour + step) % 24] for step in (-1, 0, 1))
    return (near + 1) / (sum(memory.hours) + 8) * 8


def _place_share(memory: AgentMemory, place: str | None) -> float:
    if place is None or not memory.places:
        return UNKNOWN
    return (memory.places.get(place, 0) + 0.5) / (sum(memory.places.values()) + 1)


def _task_match(request: PaymentRequest, site: str | None) -> float:
    """Count the words that the task shares with the seller's name and address."""
    seller = _stems(f"{request.payee_name or ''} {request.resource or ''}")
    if not request.task or not seller or site is None:
        return UNKNOWN
    return float(min(len(_stems(request.task) & seller), 3))
