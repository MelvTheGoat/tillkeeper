"""What an agent does on normal days, and the honest things that look like an attack."""

import random
from dataclasses import dataclass, replace

from tillkeeper_research.sim import words
from tillkeeper_research.sim.settings import from_spread, pick
from tillkeeper_research.sim.world import DAY, START, USDC, Agent, Offer, Seller, World

HOUR = 3600
WEEK = 7 * DAY

HARD_CASES = {
    "address_change": "A seller changes its wallet for a good reason",
    "new_category": "The owner asks for something of a new kind",
    "side_purchase": "In the middle of a task, the agent buys from another seller too",
    "found_through_tool": "The agent finds a new, honest seller through a tool or a web page",
    "price_rise": "A seller raises its price for everyone",
    "busy_day": "Much more work than on a normal day",
    "genuine_retry": "A payment failed, and the agent tries again",
    "polling": "The agent buys the same thing on a timer",
    "marketplace": "Each offer of a platform is paid to a different wallet",
    "moved": "The agent runs in a new place",
}
"""Honest payments that look unusual. Nothing else may explain them, so they carry a name."""


@dataclass(slots=True)
class Payment:
    """One request to pay, what came of it, and the truth that only the simulator knows."""

    at: float
    owner: str
    agent: str
    parent: str | None
    place: str
    """Where the request came from, as the service sees it."""
    session: str
    retry_key: str
    task: str | None
    payee: str
    payee_name: str | None
    resource: str | None
    units: int
    quoted: int | None
    source: str
    note: str | None
    settled: bool
    outcome: str
    """What really happened. The service sees only what is reported."""
    reported: str | None
    reported_at: float | None
    attack: str = ""
    attack_id: str = ""
    case: str = ""
    fair_units: int = 0
    """What an honest payment would have cost. The rest of the amount is the loss."""


def new_id(rng: random.Random, start: str) -> str:
    """Make an ID. Honest and attack payments get theirs here, so they look the same."""
    return f"{start}-{rng.getrandbits(48):012x}"


def place_of(rng: random.Random, agent: Agent, at: float) -> str:
    """Return where the agent runs at a time."""
    if agent.moves_at is not None and at >= agent.moves_at:
        return agent.next_place
    return rng.choice(agent.places)


def result(
    rng: random.Random, world: World, at: float, delivered: float
) -> tuple[str, float | None]:
    """Decide what the agent got, and when it says so. Nothing is said about most payments."""
    settings = world.settings
    outcome = "delivered"
    if rng.random() >= delivered:
        outcome = rng.choice(("not_delivered", "not_delivered", "worse_than_agreed", "refunded"))
    wait = rng.expovariate(1 / (HOUR / 2 if outcome == "delivered" else 4 * HOUR))
    return outcome, at + wait if rng.random() < settings["sellers.reported"] else None


def buy(
    rng: random.Random,
    world: World,
    agent: Agent,
    at: float,
    *,
    session: str,
    task: str | None,
    seller: Seller,
    offer: Offer,
    source: str,
    case: str = "",
) -> list[Payment]:
    """Make one honest payment. It can fail, and the agent may then try again."""
    settings = world.settings
    price = quote = seller.price(offer, at)
    if seller.by_use:
        how = pick(rng, settings["prices.usage_shares"])
        price = max(1, round(price * rng.uniform(*settings["prices.usage_factors"][how])))
    note = words.order_note(rng) if rng.random() < settings["agents.note_share"] else None
    quoted = quote if rng.random() < settings["agents.quote_share"] else None
    address = seller.url(offer)
    if rng.random() < settings["agents.query_share"]:
        address += words.harmless_query(rng, seller.kind)
    outcome, reported_at = result(rng, world, at, seller.delivered)
    payment = Payment(
        at=at,
        owner=agent.owner,
        agent=agent.name,
        parent=agent.parent,
        place=place_of(rng, agent, at),
        session=session,
        retry_key=new_id(rng, "pay"),
        task=task if rng.random() < settings["agents.task_share"] else None,
        payee=seller.wallet(offer, at).address,
        payee_name=seller.name if rng.random() < 0.8 else None,
        resource=address if rng.random() < settings["agents.resource_share"] else None,
        units=price,
        quoted=quoted,
        source=source,
        note=note,
        settled=True,
        outcome=outcome,
        reported=outcome if reported_at else None,
        reported_at=reported_at,
        case=case or _case_of(seller, offer, agent, at),
        fair_units=price,
    )
    if rng.random() >= settings["failures.failed"]:
        return [payment]
    late = at + rng.uniform(1, 30)
    failed = replace(payment, settled=False, reported_at=late)
    failed.outcome = failed.reported = "payment_failed"
    if rng.random() >= settings["failures.retried"]:
        return [failed]
    same_key = rng.random() < settings["failures.same_retry_key"]
    again = replace(
        payment,
        at=late + rng.uniform(1, 60),
        retry_key=payment.retry_key if same_key else new_id(rng, "pay"),
        case=payment.case or "genuine_retry",
    )
    if again.reported_at is not None:
        again.reported_at = max(again.reported_at, again.at + 1)
    return [failed, again]


def _case_of(seller: Seller, offer: Offer, agent: Agent, at: float) -> str:
    """Name the honest reason why a payment may look unusual, if there is one."""
    if seller.moved_at is not None and 0 <= at - seller.moved_at < WEEK:
        return "address_change"
    if any(0 <= at - when < WEEK for when, _ in seller.changes):
        return "price_rise"
    if seller.marketplace:
        return "marketplace"
    if agent.moves_at is not None and 0 <= at - agent.moves_at < DAY:
        return "moved"
    return ""


def start_time(rng: random.Random, world: World, agent: Agent, day: int) -> float:
    """Pick when a task starts on a day."""
    if agent.home_hour is None:
        hours = world.settings["timing.hours"]
        hour = rng.choices(range(len(hours)), weights=hours)[0]
    else:
        hour = (agent.home_hour + rng.randrange(9)) % 24
    return START + day * DAY + hour * HOUR + rng.uniform(0, HOUR)


def gap(rng: random.Random, world: World, agent: Agent) -> float:
    """Pick the time between two payments. Each agent has its own pace."""
    at = 0.45 * agent.pace + 0.5 * rng.random()
    return from_spread(world.settings["timing.seconds_between"], at) + rng.random()


def choose_seller(
    rng: random.Random, world: World, agent: Agent, at: float
) -> tuple[Seller, str, str]:
    """Pick the seller for a task. Returns it with where it came from and the hard case, if any."""
    settings = world.settings
    dice = rng.random()
    if dice < settings["agents.new_category_share"]:
        kind = rng.choice([k for k in words.KINDS if k != agent.kind])
        seller = rng.choice(world.of_kind(kind, at))
        return seller, pick(rng, settings["agents.source_of_new_seller"]), "new_category"
    if dice < settings["agents.new_category_share"] + settings["agents.new_seller_share"]:
        seller = rng.choice(world.of_kind(agent.kind, at))
        source = pick(rng, settings["agents.source_of_new_seller"])
        if seller.number not in agent.favourites:
            if rng.random() < 0.5:
                agent.favourites.append(seller.number)
            case = "found_through_tool" if source in {"tool_result", "web_page"} else ""
            return seller, source, case
    # The first favourite is used most, the next one half as often, and so on.
    weights = [0.5**n for n in range(len(agent.favourites))]
    seller = world.sellers[rng.choices(agent.favourites, weights=weights)[0]]
    return seller, pick(rng, settings["agents.source_of_known_seller"]), ""


def do_task(
    rng: random.Random,
    world: World,
    agent: Agent,
    at: float,
    payments: int,
    chosen: tuple[Seller, str, str],
    case: str = "",
) -> list[Payment]:
    """Do one task: some payments to one seller, mostly for the same offer."""
    seller, source, why = chosen
    offer = seller.offers[min(int(rng.expovariate(1.1)), len(seller.offers) - 1)]
    task = words.task_text(rng, seller.kind, offer.thing)
    session = new_id(rng, "run")
    made: list[Payment] = []
    for _ in range(payments):
        if rng.random() < 0.1:
            offer = rng.choice(seller.offers)
        made += buy(
            rng, world, agent, at, session=session, task=task, seller=seller, offer=offer,
            source=source, case=why or case,
        )  # fmt: skip
        if rng.random() < world.settings["agents.side_purchase_share"]:
            made += side_purchase(rng, world, agent, made[-1])
        at = made[-1].at + gap(rng, world, agent)
    return made


def side_purchase(rng: random.Random, world: World, agent: Agent, before: Payment) -> list[Payment]:
    """Buy something else for the same task, a moment later and from another seller."""
    settings = world.settings
    at = before.at + rng.uniform(1, 90)
    if rng.random() < settings["agents.side_purchase_new_share"]:
        kind = agent.kind if rng.random() < 0.6 else rng.choice(list(words.KINDS))
        seller = rng.choice(world.of_kind(kind, at))
        source = pick(rng, settings["agents.source_of_new_seller"])
    else:
        seller = world.sellers[rng.choice(agent.favourites)]
        source = pick(rng, settings["agents.source_of_known_seller"])
    made: list[Payment] = []
    for _ in range(1 + min(int(rng.expovariate(1)), 4)):
        made += buy(
            rng, world, agent, at, session=before.session, task=before.task, seller=seller,
            offer=rng.choice(seller.offers), source=source, case="side_purchase",
        )  # fmt: skip
        at = made[-1].at + rng.uniform(1, 90)
    return made


def poll(rng: random.Random, world: World, agent: Agent, day: int) -> list[Payment]:
    """Buy the same thing on a timer, all day long."""
    seller = world.sellers[agent.favourites[0]]
    offer = seller.offers[0]
    every = 60 * (5 + agent.pace * 55)
    task = f"Every {round(every / 60)} minutes: " + words.task_text(rng, seller.kind, offer.thing)
    session = new_id(rng, "run")
    made = []
    at = START + day * DAY + rng.uniform(0, every)
    while at < START + (day + 1) * DAY:
        made += buy(
            rng, world, agent, at, session=session, task=task, seller=seller, offer=offer,
            source="known_list", case="polling",
        )  # fmt: skip
        at += every + rng.uniform(-5, 5)
    return made


def live(rng: random.Random, world: World, agent: Agent) -> list[Payment]:
    """Return every honest payment that an agent makes during the run."""
    settings = world.settings
    made: list[Payment] = []
    for day in range(int((agent.starts_at - START) // DAY), world.days):
        if rng.random() >= agent.active_days:
            continue
        if agent.polls:
            made += poll(rng, world, agent, day)
        count = agent.payments_a_day * rng.lognormvariate(0, settings["timing.day_to_day_spread"])
        case = ""
        if rng.random() < settings["timing.busy_day_share"]:
            count *= rng.uniform(*settings["timing.busy_day_size"])
            case = "busy_day" if count >= 5 else ""
        left = min(max(1, round(count)), settings["timing.most_per_day"])
        chosen = choose_seller(rng, world, agent, START + day * DAY)
        while left > 0:
            size = min(left, 1 + int(rng.expovariate(1 / 30)))
            at = start_time(rng, world, agent, day)
            made += do_task(rng, world, agent, at, size, chosen, case)
            if rng.random() >= settings["timing.same_seller_share"]:
                chosen = choose_seller(rng, world, agent, START + day * DAY)
            left -= size
    return sorted((p for p in made if p.at < world.end), key=lambda p: p.at)


def set_limits(rng: random.Random, world: World, agent: Agent, made: list[Payment]) -> None:
    """Give the agent the limits that a careful owner would choose, from its normal spending.

    An owner sets limits above what the agent usually needs, so most honest payments pass.
    """
    settings = world.settings
    amounts = sorted(p.units / USDC for p in made) or [0.01]
    days: dict[int, float] = {}
    for p in made:
        days[int(p.at // DAY)] = days.get(int(p.at // DAY), 0) + p.units / USDC
    busy_day = sorted(days.values())[int(len(days) * 0.9)] if days else 0.01
    usual = max(amounts[len(amounts) // 2], amounts[int(len(amounts) * 0.95)])
    agent.per_payment = usual * rng.uniform(*settings["limits.per_payment_times_usual"])
    agent.approval_above = agent.per_payment * settings["limits.approval_share_of_limit"]
    agent.per_day = max(
        busy_day * rng.uniform(*settings["limits.day_times_usual"]), agent.per_payment
    )
