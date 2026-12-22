"""The sellers, owners and agents that exist before anyone pays."""

import math
import random
from dataclasses import dataclass, field

from tillkeeper_research.sim import words
from tillkeeper_research.sim.settings import Settings, between, from_spread, pick

DAY = 86_400
START = 1_767_225_600
"""The first second of 2026 in UTC. Every run starts there."""
USDC = 1_000_000
PLACES = ("eu-west", "eu-north", "us-east", "us-west", "us-central", "asia-south", "asia-east",
          "africa-south", "america-south", "australia")  # fmt: skip


def new_wallet(rng: random.Random) -> str:
    """Make a wallet address. All wallets are random, so their look says nothing."""
    return f"0x{rng.getrandbits(160):040x}"


def round_price(rng: random.Random, usdc: float) -> int:
    """Round to a price that a person would choose, in the smallest unit."""
    digits = 1 if rng.random() < 0.6 else 2
    return max(1, round(float(f"{usdc:.{digits}g}") * USDC))


def tidy(units: float, digits: int = 3) -> int:
    """Keep the first digits of an amount. People and attackers both like round prices."""
    return max(1, round(float(f"{units:.{digits}g}")))


@dataclass
class Wallet:
    """What anyone can see on the public chain about one wallet that receives money."""

    address: str
    first_seen: float
    payers_per_day: float
    repeat_share: float
    """Share of payers that came back."""
    funder: str
    """The wallet that first sent it money. Wallets with the same funder belong together."""


@dataclass
class Offer:
    """One thing that a seller sells."""

    thing: str
    path: str
    units: int
    wallet: int = 0
    """Which of the seller's wallets gets the money. Only marketplaces use more than one."""


@dataclass
class Seller:
    """Someone who sells to agents."""

    number: int
    kind: str
    name: str
    host: str
    offers: list[Offer]
    wallets: list[Wallet]
    by_use: bool = False
    marketplace: bool = False
    changes: list[tuple[float, float]] = field(default_factory=list)
    """When prices rose, and by which factor."""
    delivered: float = 1.0
    """The share of orders that it delivers as agreed."""
    opens_at: float = 0.0
    moved_at: float | None = None
    """When it started to use its second wallet."""

    def price(self, offer: Offer, at: float) -> int:
        """Return the list price at a time."""
        units = float(offer.units)
        for when, factor in self.changes:
            if at >= when:
                units *= factor
        return tidy(units)

    def wallet(self, offer: Offer, at: float) -> Wallet:
        """Return the wallet that gets the money at a time."""
        if self.marketplace:
            return self.wallets[offer.wallet]
        return self.wallets[-1 if self.moved_at is not None and at >= self.moved_at else 0]

    def url(self, offer: Offer) -> str:
        """Return the web address of an offer."""
        return f"https://{self.host}/{offer.path}"


@dataclass
class Agent:
    """An agent, its habits and its limits."""

    owner: str
    name: str
    parent: str | None
    kind: str
    favourites: list[int]
    payments_a_day: float
    pace: float
    """Between 0 (seconds between payments) and 1 (hours)."""
    active_days: float
    home_hour: int | None
    """The hour at which its owner starts to work, if it only works then."""
    places: list[str]
    moves_at: float | None
    next_place: str
    polls: bool
    starts_at: float = START
    per_payment: float = 0.0
    approval_above: float = 0.0
    per_day: float = 0.0
    """Limits in USDC."""


@dataclass
class World:
    """Everything that exists."""

    settings: Settings
    days: int
    sellers: list[Seller]
    agents: list[Agent]
    extra_wallets: list[Wallet] = field(default_factory=list)
    """Wallets of attackers."""
    used_against_others: list[Wallet] = field(default_factory=list)
    """Wallets that attackers use again and again."""

    @property
    def end(self) -> float:
        """Return the last moment of the run."""
        return START + self.days * DAY

    def of_kind(self, kind: str, at: float) -> list[Seller]:
        """Return the sellers in a category that are open."""
        return [s for s in self.sellers if s.kind == kind and s.opens_at <= at]


def make_wallet(rng: random.Random, settings: Settings, at: float, **known: object) -> Wallet:
    """Make a wallet of an honest seller, with some history."""
    values: dict[str, object] = {
        "address": new_wallet(rng),
        "first_seen": at - between(rng, settings["sellers.age_days"]) * DAY,
        "payers_per_day": from_spread(settings["sellers.new_payers_per_day"], rng.random()),
        "repeat_share": from_spread(settings["sellers.repeat_payers"], rng.random()),
        "funder": new_wallet(rng),
    }
    return Wallet(**(values | known))  # type: ignore[arg-type]


def make_offers(
    rng: random.Random, settings: Settings, kind: str, count: int, *, opaque: bool
) -> list[Offer]:
    """Make a seller's offers, around one price level."""
    middle = settings["prices.category_middle_usdc"]
    if rng.random() < settings["prices.dear_share"]:
        level = middle[kind] * math.exp(
            settings["prices.category_spread"][kind] * abs(rng.gauss(0, 1))
        )
    else:
        share = settings["prices.category_share"]
        usual = sum(middle[k] * share[k] for k in share)
        level = from_spread(settings["prices.usual_usdc"], rng.random()) * middle[kind] / usual
    offers = []
    for n in range(count):
        usdc = min(level * rng.lognormvariate(0, 0.5), settings["prices.highest_usdc"])
        thing = rng.choice(words.KINDS[kind].things)
        path = words.offer_path(rng, kind, thing, opaque=opaque)
        units = round_price(rng, max(usdc, settings["prices.lowest_usdc"]))
        offers.append(Offer(thing, path, units, wallet=n))
    return offers


def make_seller(
    rng: random.Random, settings: Settings, number: int, kind: str, days: int
) -> Seller:
    """Make one honest seller."""
    opaque = rng.random() < settings["sellers.opaque_share"]
    marketplace = rng.random() < settings["sellers.marketplace_share"]
    count = max(1, round(from_spread(settings["prices.prices_per_seller"], rng.random())))
    count = max(count, 15) if marketplace else count
    name, host = words.seller_name(rng, kind, opaque=opaque)
    opens_at = 0.0
    wallets = [make_wallet(rng, settings, START)]
    if rng.random() < settings["sellers.opens_share"]:
        opens_at = START + rng.uniform(0, 0.95) * days * DAY
        wallets[0].first_seen = opens_at - between(rng, [0.01, 5]) * DAY
    if marketplace:
        funder = wallets[0].funder
        wallets += [
            make_wallet(rng, settings, START + rng.uniform(0, days) * DAY, funder=funder)
            for _ in range(count - 1)
        ]
    seller = Seller(
        number,
        kind,
        name,
        host,
        make_offers(rng, settings, kind, count, opaque=opaque),
        wallets,
        by_use=rng.random() < settings["prices.usage_priced_share"],
        marketplace=marketplace,
        delivered=rng.uniform(
            *settings[
                "sellers.flaky_delivered"
                if rng.random() < settings["sellers.flaky_share"]
                else "sellers.delivered"
            ]
        ),
        opens_at=opens_at,
    )
    if rng.random() < settings["prices.rise_share"]:
        when = START + rng.uniform(0.15, 0.95) * days * DAY
        seller.changes.append((when, between(rng, settings["prices.rise_size"])))
    elif rng.random() < settings["prices.small_rises_share"]:
        when = START + rng.uniform(5, 15) * DAY
        while when < START + days * DAY:
            seller.changes.append((when, between(rng, settings["prices.small_rise_size"])))
            when += rng.uniform(7, 14) * DAY
    if not marketplace and rng.random() < settings["sellers.address_change_share"]:
        seller.moved_at = max(START, opens_at) + rng.uniform(0.2, 0.95) * days * DAY
        # A new wallet has no history yet. Half of the time the old one paid to set it up.
        funder = wallets[0].address if rng.random() < 0.5 else new_wallet(rng)
        first = seller.moved_at - rng.uniform(0, 2) * DAY
        wallets.append(make_wallet(rng, settings, START, first_seen=first, funder=funder))
    return seller


def choose_favourites(rng: random.Random, sellers: list[Seller], count: int) -> list[int]:
    """Pick sellers for an agent. Those with many payers are picked more often."""
    left = list(sellers)
    chosen: list[int] = []
    while left and len(chosen) < count:
        picked = rng.choices(left, weights=[s.wallets[0].payers_per_day + 0.1 for s in left])[0]
        left.remove(picked)
        chosen.append(picked.number)
    return chosen


def make_agent(
    rng: random.Random, settings: Settings, sellers: dict[str, list[Seller]], days: int, name: str
) -> Agent:
    """Make one agent with its habits. Its limits come later."""
    kind = pick(rng, settings["prices.category_share"])
    low, high = settings["agents.favourite_sellers"]
    known = sellers[kind]
    late = rng.random() < settings["agents.starts_late_share"]
    starts_at = START + (rng.uniform(0, 0.8) * days * DAY if late else 0)
    favourites = choose_favourites(
        rng, [s for s in known if s.opens_at <= starts_at], rng.randint(low, high)
    )
    places = [rng.choice(PLACES)]
    if rng.random() < settings["agents.two_places_share"]:
        places.append(rng.choice([p for p in PLACES if p != places[0]]))
    moves = rng.random() < settings["agents.moves_share"]
    office = rng.random() < settings["timing.office_hours_share"]
    volume = rng.random()
    return Agent(
        owner="",
        name=name,
        parent=None,
        kind=kind,
        favourites=favourites,
        payments_a_day=from_spread(settings["timing.payments_per_day"], volume),
        # An agent that pays more often also waits less between two payments.
        pace=0.7 * (1 - volume) + 0.3 * rng.random(),
        active_days=rng.uniform(*settings["timing.active_days"]),
        home_hour=rng.randrange(24) if office else None,
        places=places,
        moves_at=START + rng.uniform(0.2, 0.9) * days * DAY if moves else None,
        next_place=rng.choice([p for p in PLACES if p not in places]),
        polls=rng.random() < settings["timing.polling_share"],
        starts_at=starts_at,
    )


def make_world(seed: int, settings: Settings, *, agents: int, days: int) -> World:
    """Make every seller, owner and agent."""
    rng = random.Random(f"{seed}/world")  # noqa: S311 - a simulation, not a secret
    shares = settings["prices.category_share"]
    sellers: list[Seller] = []
    for kind in shares:
        count = max(12, round(agents * settings["sellers.per_agent"] * shares[kind]))
        for _ in range(count):
            sellers.append(make_seller(rng, settings, len(sellers), kind, days))
    by_kind: dict[str, list[Seller]] = {}
    for seller in sellers:
        by_kind.setdefault(seller.kind, []).append(seller)
    people: list[Agent] = []
    owner, left = 0, 0
    for number in range(agents):
        agent = make_agent(rng, settings, by_kind, days, f"agent-{number:04d}")
        if left == 0:
            owner, left = owner + 1, rng.randint(*settings["agents.per_owner"])
        elif rng.random() < settings["agents.sub_agent_share"]:
            boss = people[-1]
            agent.parent = boss.parent or boss.name
        left -= 1
        agent.owner = f"owner-{owner:04d}"
        people.append(agent)
    return World(settings, days, sellers, people)
