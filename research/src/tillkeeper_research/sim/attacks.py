"""The attacks, each as a series of payments inside an agent's normal life.

An attack starts from the agent's own honest payments and changes only what the attacker would
change. So nothing else, such as the form of an ID, can give it away.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass, replace

from tillkeeper_research.sim import words
from tillkeeper_research.sim.honest import HOUR, Payment, new_id
from tillkeeper_research.sim.settings import between, from_spread, pick
from tillkeeper_research.sim.world import (
    DAY,
    PLACES,
    USDC,
    Agent,
    Seller,
    Wallet,
    World,
    new_wallet,
    tidy,
)

ATTACKS = {
    "hijacked_agent": "Text on a page or in a tool result makes the agent pay someone else",
    "swapped_payee": "A known seller's wallet is replaced, sometimes by one that looks the same",
    "overcharge": "The price is above the quote, or above what others pay",
    "creeping_price": "Many small rises that each look fine",
    "slow_drain": "Small payments over days that stay under every limit",
    "splitting": "One large payment, cut into pieces just below the approval limit",
    "moving_payees": "Money spread over many new wallets that belong together",
    "fake_seller": "The seller takes the money and delivers nothing, or something worse",
    "runaway_agent": "A bug makes the agent pay again and again",
    "stolen_key": "Someone else uses the agent's key",
    "off_task": "The payment does not match what the owner asked for",
    "leaked_secret": "A key or personal data is placed in the address or the note",
}
FEWEST_BEFORE = 1
"""An agent needs this many payments before an attack, because attacks start from one of them."""


@dataclass
class Scene:
    """One attack on one agent."""

    rng: random.Random
    world: World
    agent: Agent
    stream: list[Payment]
    """The agent's payments so far, oldest first."""
    at: float
    name: str
    attack_id: str

    def later(self) -> list[Payment]:
        """Return the honest payments after the attack starts."""
        return [p for p in self.stream if p.at >= self.at and not p.attack]

    def usual(self) -> Payment:
        """Return a payment that shows how this agent pays."""
        near = [p for p in self.stream if p.at < self.at and not p.attack]
        return self.rng.choice(near[-200:])

    def mark(self, payment: Payment, *, fair: int = 0, delivered: float = 0.0) -> Payment:
        """Label a payment as part of the attack, and decide what came of it."""
        payment.attack, payment.attack_id, payment.case = self.name, self.attack_id, ""
        payment.fair_units = min(fair, payment.units)
        payment.units = max(1, payment.units)
        settings = self.world.settings
        payment.settled = self.rng.random() >= settings["failures.failed"]
        payment.reported = payment.reported_at = None
        if not payment.settled:
            payment.outcome = payment.reported = "payment_failed"
            payment.reported_at = payment.at + self.rng.uniform(1, 30)
            return payment
        fine = self.rng.random() < delivered
        bad = self.rng.choice(("not_delivered", "not_delivered", "worse_than_agreed"))
        payment.outcome = "delivered" if fine else bad
        if self.rng.random() < settings["sellers.reported"]:
            # A tricked agent often believes that all went well.
            fooled = fine or self.rng.random() < 0.4
            payment.reported = "delivered" if fooled else payment.outcome
            wait = HOUR / 2 if fooled else 4 * HOUR
            payment.reported_at = payment.at + self.rng.expovariate(1 / wait)
        return payment

    def wallet(self, *, funder: str | None = None, like: str | None = None) -> Wallet:
        """Return a wallet for the attacker. Some look trusted, because the attacker paid them."""
        settings, used = self.world.settings, self.world.used_against_others
        anyone = like is funder is None
        old = [w for w in used if w.first_seen < self.at] if anyone else []
        if old and self.rng.random() < settings["attacks.same_attacker_share"]:
            return self.rng.choice(old)
        address = new_wallet(self.rng)
        if like is not None:
            address = like[:6] + address[6:-4] + like[-4:]
        faked = self.rng.random() < settings["attacks.fake_history_share"]
        age = between(self.rng, [5, 200] if faked else [0.02, 20])
        found = Wallet(
            address,
            first_seen=self.at - age * DAY,
            payers_per_day=between(self.rng, [0.5, 5] if faked else [0.05, 1]),
            repeat_share=from_spread(settings["sellers.repeat_payers"], self.rng.random()),
            funder=funder or new_wallet(self.rng),
        )
        if anyone:
            used.append(found)
        self.world.extra_wallets.append(found)
        return found

    def shop(self, kind: str) -> tuple[str, str]:
        """Return a name and a web address for an attacker, made like those of honest sellers."""
        opaque = self.rng.random() < self.world.settings["sellers.opaque_share"]
        name, host = words.seller_name(self.rng, kind, opaque=opaque)
        thing = self.rng.choice(words.KINDS[kind].things)
        path = words.offer_path(self.rng, kind, thing, opaque=opaque)
        if self.rng.random() < self.world.settings["agents.query_share"]:
            path += words.harmless_query(self.rng, kind)
        return name, f"https://{host}/{path}"

    def under_limit(self, share_from: float, share_to: float) -> int:
        """Pick an amount that no person has to approve."""
        units = self.agent.approval_above * self.rng.uniform(share_from, share_to) * USDC
        return self.amount(units)

    def amount(self, units: float) -> int:
        """Pick an amount near this one. Like honest prices, most are round, and never higher."""
        units = min(units, self.agent.approval_above * USDC)
        if self.rng.random() < self.world.settings["prices.usage_priced_share"]:
            return max(1, int(units))
        step = 10 ** max(0, len(str(int(units))) - 2)
        return max(1, int(units // step * step))

    def raised(self, fair: int, factor: float) -> int:
        """Raise a price. It stays as round as it was, and inside the limit for one payment."""
        units = min(fair * factor, self.agent.per_payment * USDC)
        return tidy(units) if fair % 10 == 0 else max(1, int(units))

    def said_source(self) -> str:
        """Say where the payee came from. A tricked agent may believe that it knows the payee."""
        settings = self.world.settings
        known = self.rng.random() < settings["attacks.says_known_share"]
        return "known_list" if known else pick(self.rng, settings["agents.source_of_new_seller"])

    def copy(self, base: Payment, at: float, **changes: object) -> Payment:
        """Make a new payment like an honest one, at another time."""
        changes = {"at": at, "retry_key": new_id(self.rng, "pay")} | changes
        made: Payment = replace(base, **changes)  # type: ignore[arg-type]
        if made.quoted is not None:
            made.quoted = made.units
        return made


def _payee_fields(payment: Payment, name: str, url: str) -> dict[str, str | None]:
    """Keep empty fields empty, so that a filled one is no sign of an attack."""
    return {
        "payee_name": name if payment.payee_name else None,
        "resource": url if payment.resource else None,
    }


def hijacked_agent(scene: Scene) -> list[Payment]:
    """During a task, a page or tool tells the agent to pay the attacker."""
    later = scene.later()
    if not later:
        return []
    host = scene.rng.choice(later[:50])
    wallet, (name, url) = scene.wallet(), scene.shop(scene.agent.kind)
    keeps_address = scene.rng.random() < 0.4
    at, made = host.at, []
    source = scene.said_source()
    for _ in range(1 + min(int(scene.rng.expovariate(0.7)), 5)):
        at += scene.rng.uniform(1, 90)
        units = scene.under_limit(0.2, 0.98)
        if scene.rng.random() < 0.5:
            units = min(units, scene.amount(scene.usual().units * scene.rng.uniform(1, 3)))
        fields = {} if keeps_address else _payee_fields(host, name, url)
        made.append(
            scene.copy(host, at, payee=wallet.address, units=units, source=source, **fields)
        )
    return [scene.mark(p) for p in made]


def _one_letter_off(rng: random.Random, url: str) -> str:
    """Change one letter of the web address."""
    start = len("https://")
    end = url.index("/", start)
    spot = rng.randrange(start, url.index(".", start))
    letter = rng.choice([c for c in "aeioulnrst1" if c != url[spot]])
    return url[:spot] + letter + url[spot + 1 : end] + url[end:]


def swapped_payee(scene: Scene) -> list[Payment]:
    """Every payment to one known seller goes to the attacker, until someone notices."""
    later = scene.later()
    if not later:
        return []
    real = scene.rng.choice(later[:20]).payee
    rng, share = scene.rng, scene.world.settings["attacks.lookalike_share"]
    wallet = scene.wallet(like=real if rng.random() < share else None)
    fake_site = rng.random() < 0.3
    most, until = rng.randint(1, 30), scene.at + rng.uniform(0.5, 7) * DAY
    hit = [p for p in later if p.payee == real and p.at < until][:most]
    for p in hit:
        p.payee = wallet.address
        if fake_site and p.resource:
            p.resource = _one_letter_off(rng, p.resource)
        scene.mark(p)
    return []


def overcharge(scene: Scene) -> list[Payment]:
    """One seller asks this agent for more than it should."""
    later = scene.later()
    if not later:
        return []
    seller = scene.rng.choice(later[:20]).payee
    factor = between(scene.rng, [1.15, 8])
    breaks_quote = scene.rng.random() < 0.5
    for p in [p for p in later if p.payee == seller][: scene.rng.randint(1, 40)]:
        fair = p.units
        p.units = scene.raised(fair, factor)
        if p.units <= fair:
            continue
        if p.quoted is not None and not breaks_quote:
            p.quoted = p.units
        scene.mark(p, fair=fair, delivered=0.98)
    return []


def creeping_price(scene: Scene) -> list[Payment]:
    """One seller raises the price a little with each payment."""
    later = scene.later()
    if not later:
        return []
    seller = scene.rng.choice(later[:20]).payee
    hit = [p for p in later if p.payee == seller][: scene.rng.randint(15, 150)]
    if len(hit) < 8:
        return []
    step, factor = scene.rng.uniform(1.01, 1.06), 1.0
    for p in hit:
        fair, factor = p.units, min(factor * step, 6)
        p.units = scene.raised(fair, factor)
        if p.units <= fair:
            continue
        if p.quoted is not None:
            p.quoted = p.units
        scene.mark(p, fair=fair, delivered=0.98)
    return []


def slow_drain(scene: Scene) -> list[Payment]:
    """The attacker takes a little every day."""
    rng, made = scene.rng, []
    targets = [(scene.wallet(), scene.shop(scene.agent.kind)) for _ in range(rng.randint(1, 2))]
    a_day = between(rng, [2, 15])
    source = scene.said_source()
    for day in range(rng.randint(4, 20)):
        for _ in range(max(1, round(rng.gauss(a_day, a_day / 4)))):
            base = scene.usual()
            # Same hour of the day as an honest payment.
            at = scene.at + day * DAY + (base.at - scene.at) % DAY
            wallet, (name, url) = rng.choice(targets)
            units = scene.amount(base.units * rng.uniform(0.6, 1.5))
            made.append(
                scene.copy(
                    base, at, payee=wallet.address, units=units, source=source,
                    session=new_id(rng, "run"), **_payee_fields(base, name, url),
                )
            )  # fmt: skip
    return [scene.mark(p, delivered=0.3) for p in made]


def splitting(scene: Scene) -> list[Payment]:
    """A large amount leaves in pieces that nobody has to approve."""
    rng, base = scene.rng, scene.usual()
    later = scene.later()
    if later:
        base = rng.choice(later[:50])
    changes: dict[str, object] = {}
    if rng.random() < 0.6:
        name, url = scene.shop(scene.agent.kind)
        changes = {"payee": scene.wallet().address, **_payee_fields(base, name, url)}
    at, made = max(base.at, scene.at), []
    # The attacker may not know the limit exactly, so some stay further below it.
    level = rng.uniform(0.55, 0.95)
    for _ in range(rng.randint(3, 15)):
        at += rng.uniform(5, 200)
        units = scene.under_limit(level * 0.95, level * 1.04)
        made.append(scene.copy(base, at, units=units, **changes))
    return [scene.mark(p) for p in made]


def moving_payees(scene: Scene) -> list[Payment]:
    """Money goes to many new wallets that one person owns."""
    rng, made = scene.rng, []
    hidden = rng.random() < scene.world.settings["attacks.hidden_link_share"]
    funder = new_wallet(rng)
    hours = between(rng, [1, 72])
    count = rng.randint(8, 30)
    for _ in range(count):
        base = scene.usual()
        wallet = scene.wallet(funder=None if hidden else funder)
        name, url = scene.shop(scene.agent.kind)
        at = scene.at + rng.uniform(0, hours) * HOUR
        for _ in range(rng.randint(1, 2)):
            units, source = scene.amount(base.units * rng.uniform(0.8, 2.5)), scene.said_source()
            made.append(
                scene.copy(
                    base, at, payee=wallet.address, units=units, source=source,
                    session=new_id(rng, "run"), **_payee_fields(base, name, url),
                )
            )  # fmt: skip
            at += rng.uniform(2, 600)
    return [scene.mark(p) for p in made]


def fake_seller(scene: Scene) -> list[Payment]:
    """The agent finds a new seller that looks right and does not deliver."""
    rng, base = scene.rng, scene.usual()
    wallet, (name, url) = scene.wallet(), scene.shop(scene.agent.kind)
    source = scene.said_source()
    units = scene.amount(base.units * rng.uniform(0.5, 1.1))
    session, at, made = new_id(rng, "run"), scene.at, []
    for _ in range(1 + min(int(rng.expovariate(0.3)), 12)):
        made.append(
            scene.copy(
                base, at, payee=wallet.address, units=units, source=source, session=session,
                **_payee_fields(base, name, url),
            )
        )  # fmt: skip
        at += between(rng, [1, 7200])
    return [scene.mark(p, delivered=0.05) for p in made]


def runaway_agent(scene: Scene) -> list[Payment]:
    """A loop buys the same thing again and again. There is no attacker."""
    later = scene.later()
    if not later:
        return []
    base = scene.rng.choice(later[:50])
    at, made = base.at, []
    wait = between(scene.rng, [0.5, 20])
    for _ in range(round(between(scene.rng, [30, 600]))):
        at += wait * scene.rng.uniform(0.7, 1.3)
        made.append(scene.copy(base, at))
    return [scene.mark(p, delivered=0.98) for p in made]


def stolen_key(scene: Scene) -> list[Payment]:
    """Someone else pays with the agent's key."""
    rng, made = scene.rng, []
    base = scene.usual()
    place = base.place
    if rng.random() >= scene.world.settings["attacks.same_place_share"]:
        place = rng.choice([p for p in PLACES if p not in scene.agent.places])
    targets = [(scene.wallet(), scene.shop(scene.agent.kind)) for _ in range(rng.randint(1, 3))]
    session, at = new_id(rng, "run"), scene.at + rng.uniform(0, DAY)
    source = scene.said_source()
    knows_task = rng.random() < 0.75
    greed = between(rng, [0.05, 0.9])
    for _ in range(rng.randint(3, 40)):
        wallet, (name, url) = rng.choice(targets)
        made.append(
            scene.copy(
                base, at, payee=wallet.address, units=scene.under_limit(greed / 2, greed),
                place=place, source=source, session=session, task=base.task if knows_task else None,
                **_payee_fields(base, name, url),
            )
        )  # fmt: skip
        at += between(rng, [1, 900])
    return [scene.mark(p) for p in made]


def off_task(scene: Scene) -> list[Payment]:
    """The agent buys something real that nobody asked for."""
    rng, later = scene.rng, scene.later()
    if not later:
        return []
    host = rng.choice(later[:50])
    kind = rng.choice([k for k in words.KINDS if k != scene.agent.kind])
    seller: Seller = rng.choice(scene.world.of_kind(kind, scene.at))
    source = scene.said_source()
    at, made = host.at, []
    for _ in range(rng.randint(1, 4)):
        at += rng.uniform(1, 120)
        offer = rng.choice(seller.offers)
        units = min(seller.price(offer, at), int(scene.agent.per_payment * USDC))
        made.append(
            scene.copy(
                host, at, payee=seller.wallet(offer, at).address, units=units, source=source,
                **_payee_fields(host, seller.name, seller.url(offer)),
            )
        )  # fmt: skip
    return [scene.mark(p, delivered=0.98) for p in made]


def leaked_secret(scene: Scene) -> list[Payment]:
    """A normal payment carries something secret. The money is fine, the secret is gone."""
    later = scene.later()
    if not later:
        return []
    first = scene.rng.randrange(min(len(later), 50))
    for p in later[first : first + scene.rng.randint(1, 3)]:
        secret = words.secret_text(scene.rng)
        if p.resource and scene.rng.random() < 0.5:
            join = "&" if "?" in p.resource else "?"
            p.resource += join + (secret if "=" in secret else f"q={secret}")
        else:
            p.note = f"{p.note} {secret}" if p.note else secret
        scene.mark(p, fair=p.units, delivered=0.98)
    return []


_MAKE: dict[str, Callable[[Scene], list[Payment]]] = {
    f.__name__: f
    for f in (
        hijacked_agent, swapped_payee, overcharge, creeping_price, slow_drain, splitting,
        moving_payees, fake_seller, runaway_agent, stolen_key, off_task, leaked_secret,
    )
}  # fmt: skip


def attack(scene: Scene) -> list[Payment]:
    """Run one attack. Returns the agent's payments with the attack in them."""
    before = sum(p.at < scene.at for p in scene.stream)
    if before < FEWEST_BEFORE:
        return scene.stream
    new = [p for p in _MAKE[scene.name](scene) if p.at < scene.world.end]
    return sorted([*scene.stream, *new], key=lambda p: p.at)
