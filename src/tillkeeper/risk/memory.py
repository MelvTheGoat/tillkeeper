"""What Tillkeeper remembers about an agent, so that it can tell normal from strange.

The live service keeps one memory per agent, and training builds the same memory from past
payments. So a model always sees the same numbers in training and in real use.

A memory stays small. Old habits fade, and the payees and offers used longest ago are dropped. It
learns only from payments that were allowed, so an attack that was stopped teaches it nothing.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from hashlib import blake2b
from operator import attrgetter
from typing import Any
from urllib.parse import urlsplit

from tillkeeper.contracts import PaymentRequest

HOUR = 3600.0
DAY = 24 * HOUR
FADE = 0.99
"""Each new payment counts this much more than the one before it."""
MOST_PAYEES = 300
MOST_OFFERS = 300
MOST_RECENT = 200
WELL_KNOWN_PLACES = 20
COMPLAINTS = frozenset({"not_delivered", "worse_than_agreed", "refunded"})


def over_quote(request: PaymentRequest) -> float | None:
    """Return the logarithm of the price divided by the quote."""
    if request.quoted_amount is None or not request.amount:
        return None
    return math.log(request.amount / max(request.quoted_amount, 1))


def offer_of(resource: str | None) -> tuple[str | None, str | None]:
    """Return the site and the offer in an address. The part after "?" is left out."""
    if not resource:
        return None, None
    try:
        parts = urlsplit(resource)
    except ValueError:
        return None, None
    site = parts.netloc.rpartition("@")[2].lower()
    if not site:
        return None, blake2b(resource.partition("?")[0].encode(), digest_size=6).hexdigest()
    # A path can hold something private, so only a fingerprint of it is kept.
    path = blake2b(parts.path.rstrip("/").encode(), digest_size=6).hexdigest()
    return site, f"{site}/{path}"


@dataclass(slots=True)
class Habit:
    """The usual size of something, as a fading average and spread."""

    weight: float = 0.0
    mean: float = 0.0
    square: float = 0.0
    """The fading sum of squared distances from the mean."""

    def learn(self, value: float, fade: float = FADE) -> None:
        """Add one value."""
        self.weight = self.weight * fade + 1
        step = value - self.mean
        self.mean += step / self.weight
        self.square = self.square * fade + step * (value - self.mean)

    def distance(self, value: float, usual_spread: float, lean: float = 5.0) -> float:
        """Say how many spreads a value is from the mean.

        With little history the spread leans towards `usual_spread`, so that the second payment of
        a new agent is not a surprise only because it differs from the first. `lean` says how many
        payments that guess is worth.
        """
        if not self.weight:
            return math.nan
        spread = (self.square + lean * usual_spread**2) / (self.weight + lean)
        return (value - self.mean) / math.sqrt(spread)


@dataclass(slots=True)
class PayeeRecord:
    """What one agent, or one owner, went through with a payee."""

    first_at: float
    last_at: float
    count: int = 0
    bad: int = 0
    """Times that the agent said that nothing came, or something worse."""


@dataclass(slots=True)
class OfferRecord:
    """The prices that one agent paid for one offer."""

    first_price: float
    last_price: float
    lowest: float
    last_at: float
    count: int = 1
    rises: int = 0
    """Rises in a row, without a fall between them."""
    weight: float = 1.0
    mean: float = 0.0
    square: float = 0.0
    """The usual price of this offer, as a `Habit` of its logarithm."""

    def habit(self) -> Habit:
        """Return the usual price and how much it goes up and down."""
        return Habit(self.weight, self.mean, self.square)


@dataclass(slots=True)
class SiteRecord:
    """The payees that one site asked an agent to pay."""

    payee: str
    count: int = 0
    payees: int = 1


@dataclass(slots=True)
class Recent:
    """One payment of the last day."""

    at: float
    usd: float
    payee: str
    offer: str | None
    new_payee: bool


class AgentMemory:
    """Everything that Tillkeeper remembers about one agent."""

    def __init__(self) -> None:
        self.count = 0
        self.first_at = self.last_at = 0.0
        self.largest = 0.0
        self.amount, self.gap = Habit(), Habit()
        self.day_count, self.day_spend = Habit(), Habit()
        self.over_quote = Habit()
        self.today = (0, 0, 0.0)
        """The day, its payments and its spending so far."""
        self.hours = [0.0] * 24
        self.places: dict[str, float] = {}
        self.payees: dict[str, PayeeRecord] = {}
        self.sites: dict[str, SiteRecord] = {}
        self.offers: dict[str, OfferRecord] = {}
        self.recent: list[Recent] = []

    def learn(
        self,
        at: float,
        usd: float,
        payee: str,
        resource: str | None = None,
        place: str | None = None,
        over_quote: float | None = None,
    ) -> None:
        """Remember a payment that was let through."""
        site, offer = offer_of(resource)
        if self.count:
            self.gap.learn(math.log1p(max(0.0, at - self.last_at)))
        self.first_at = self.first_at or at
        self.last_at = max(self.last_at, at)
        self.count += 1
        self.largest = max(self.largest * 0.9995, usd)
        self.amount.learn(math.log(usd))
        self._learn_day(at, usd)
        if over_quote is not None:
            self.over_quote.learn(over_quote)
        self.hours = [h * FADE for h in self.hours]
        self.hours[int(at % DAY // HOUR)] += 1
        if place is not None:
            self.places[place] = self.places.get(place, 0) + 1
            if len(self.places) > WELL_KNOWN_PLACES:
                del self.places[min(self.places, key=self.places.__getitem__)]
        self._learn_payee(at, usd, payee, offer)
        if site is not None:
            self._learn_site(site, payee)
        if offer is not None:
            self._learn_offer(at, usd, offer)

    def _learn_day(self, at: float, usd: float) -> None:
        day, count, spend = self.today
        now = int(at // DAY)
        if now != day:
            if count:
                self.day_count.learn(math.log(count), 0.95)
                self.day_spend.learn(math.log(spend), 0.95)
            count, spend = 0, 0.0
        self.today = (now, count + 1, spend + usd)

    def _learn_payee(self, at: float, usd: float, payee: str, offer: str | None) -> None:
        known = self.payees.pop(payee, None)
        self.recent = [r for r in self.recent[1 - MOST_RECENT :] if r.at > at - DAY]
        self.recent.append(Recent(at, usd, payee, offer, known is None))
        # Taking it out and putting it back keeps the payees in order of last use.
        self.payees[payee] = known = known or PayeeRecord(at, at)
        known.last_at, known.count = at, known.count + 1
        _drop_oldest(self.payees, MOST_PAYEES)

    def _learn_site(self, site: str, payee: str) -> None:
        known = self.sites.pop(site, None)
        self.sites[site] = known = known or SiteRecord(payee)
        if known.payee != payee:
            known.payee, known.payees = payee, known.payees + 1
        known.count += 1
        _drop_oldest(self.sites, MOST_PAYEES)

    def _learn_offer(self, at: float, usd: float, offer: str) -> None:
        known = self.offers.pop(offer, None)
        if known is None:
            self.offers[offer] = OfferRecord(usd, usd, usd, at, mean=math.log(usd))
            _drop_oldest(self.offers, MOST_OFFERS)
            return
        if usd > known.last_price * 1.001:
            known.rises += 1
        elif usd < known.last_price * 0.999:
            known.rises = 0
        habit = known.habit()
        habit.learn(math.log(usd), 0.95)
        known.weight, known.mean, known.square = habit.weight, habit.mean, habit.square
        known.last_price, known.lowest = usd, min(known.lowest, usd)
        known.last_at, known.count = at, known.count + 1
        self.offers[offer] = known

    def hear(self, payee: str, outcome: str) -> None:
        """Remember what an agent said about a payment.

        Only a complaint counts. Praise is ignored, because an agent's word may never lower a risk.
        """
        known = self.payees.get(payee)
        if known is not None and outcome in COMPLAINTS:
            known.bad += 1

    def save(self) -> dict[str, Any]:
        """Return the memory as plain data."""
        return {
            "n": [self.count, self.first_at, self.last_at, self.largest],
            "habits": [
                [h.weight, h.mean, h.square]
                for h in (self.amount, self.gap, self.day_count, self.day_spend, self.over_quote)
            ],
            "today": list(self.today),
            "hours": self.hours,
            "places": self.places,
            "payees": {k: _plain(v) for k, v in self.payees.items()},
            "sites": {k: _plain(v) for k, v in self.sites.items()},
            "offers": {k: _plain(v) for k, v in self.offers.items()},
            "recent": [_plain(r) for r in self.recent],
        }

    @classmethod
    def load(cls, data: Mapping[str, Any]) -> "AgentMemory":
        """Read a memory back."""
        memory = cls()
        memory.count, memory.first_at, memory.last_at, memory.largest = data["n"]
        habits = [Habit(*h) for h in data["habits"]]
        memory.amount, memory.gap, memory.day_count, memory.day_spend, memory.over_quote = habits
        day, count, spend = data["today"]
        memory.today = (day, count, spend)
        memory.hours, memory.places = list(data["hours"]), dict(data["places"])
        memory.payees = {k: PayeeRecord(*v) for k, v in data["payees"].items()}
        memory.sites = {k: SiteRecord(*v) for k, v in data["sites"].items()}
        memory.offers = {k: OfferRecord(*v) for k, v in data["offers"].items()}
        memory.recent = [Recent(*r) for r in data["recent"]]
        return memory


def _plain(record: Any) -> tuple[Any, ...]:
    values: tuple[Any, ...] = _READ[type(record)](record)
    return values


_READ = {
    kind: attrgetter(*(field.name for field in fields(kind)))
    for kind in (PayeeRecord, OfferRecord, SiteRecord, Recent)
}


def _drop_oldest(records: dict[str, Any], most: int) -> None:
    if len(records) > most:
        del records[next(iter(records))]


@dataclass(frozen=True, slots=True)
class PayeeFacts:
    """What we know about a payee from outside this agent. Every part can be unknown."""

    owner_count: int = 0
    """Payments that other agents of the same owner made to it."""
    others: int | None = None
    """Other owners that paid it."""
    first_seen: float | None = None
    """When the public chain first shows it."""
    payers_per_day: float | None = None
    repeat_share: float | None = None
    """The share of its payers that came back."""
    funder: str | None = None
    """The wallet that first gave it money."""
    linked: int = 0
    """New payees of this owner in the last days that got their first money from the same place."""


@dataclass(frozen=True, slots=True)
class PriceFacts:
    """What other owners pay for the same offer."""

    middle: float | None = None
    owners: int = 0


NO_PAYEE_FACTS = PayeeFacts()
NO_PRICE_FACTS = PriceFacts()


@dataclass(frozen=True, slots=True)
class Around:
    """Everything outside the request and the agent's memory that a score may use."""

    at: float
    usd: float
    """What the payment is worth in the owner's currency."""
    approval_limit: float | None = None
    place: str | None = None
    payee: PayeeFacts = NO_PAYEE_FACTS
    price: PriceFacts = NO_PRICE_FACTS


type Row = Sequence[float]
type Asked = tuple[PaymentRequest, AgentMemory, Around]
