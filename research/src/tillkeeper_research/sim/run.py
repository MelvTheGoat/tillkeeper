"""Run the simulator and return its data as tables."""

import random
from dataclasses import asdict, dataclass, fields

import polars as pl

from tillkeeper_research.sim import attacks, honest
from tillkeeper_research.sim.settings import Settings
from tillkeeper_research.sim.world import DAY, START, World, make_world

MONTH = 30


@dataclass(frozen=True)
class Simulation:
    """One finished run."""

    payments: pl.DataFrame
    """Every request to pay, oldest first."""
    agents: pl.DataFrame
    wallets: pl.DataFrame
    """What the public chain shows about each wallet that received money."""


def _agent_payments(seed: int, world: World, number: int) -> list[honest.Payment]:
    """Return one agent's payments. Each agent has its own random numbers."""
    agent = world.agents[number]
    rng = random.Random(f"{seed}/{agent.name}")  # noqa: S311 - a simulation, not a secret
    stream = honest.live(rng, world, agent)
    honest.set_limits(rng, world, agent, stream)
    settings = world.settings
    quiet = (agent.starts_at - START) / DAY + settings["attacks.quiet_days"]
    each = MONTH / settings["attacks.per_agent_and_month"]
    day = quiet + rng.expovariate(1 / each)
    while day < world.days:
        name = rng.choice(list(attacks.ATTACKS))
        scene = attacks.Scene(
            rng, world, agent, stream, START + day * DAY, name, honest.new_id(rng, "attack")
        )
        stream = attacks.attack(scene)
        day += rng.expovariate(1 / each)
    return stream


def simulate(seed: int, settings: Settings, *, agents: int = 300, days: int = 60) -> Simulation:
    """Run everything. The same seed, settings and sizes always give the same tables."""
    world = make_world(seed, settings, agents=agents, days=days)
    streams = [_agent_payments(seed, world, n) for n in range(len(world.agents))]
    every = sorted((p for s in streams for p in s), key=lambda p: (p.at, p.agent, p.retry_key))
    names = [f.name for f in fields(honest.Payment)]
    payments = pl.DataFrame(
        {name: [getattr(p, name) for p in every] for name in names},
        schema_overrides={"units": pl.Int64, "quoted": pl.Int64, "reported_at": pl.Float64},
    )
    people = pl.DataFrame(
        [
            {
                "owner": a.owner,
                "agent": a.name,
                "parent": a.parent,
                "per_payment": a.per_payment,
                "approval_above": a.approval_above,
                "per_day": a.per_day,
                "starts_at": a.starts_at,
            }
            for a in world.agents
        ],
        infer_schema_length=None,
    )
    known = [w for s in world.sellers for w in s.wallets] + world.extra_wallets
    first_paid = payments.group_by(address="payee").agg(first_paid=pl.col("at").min())
    wallets = (
        pl.DataFrame([asdict(w) for w in known])
        .join(first_paid, on="address", how="left", maintain_order="left")
        # A payment also puts a wallet on the public chain.
        .with_columns(first_seen=pl.min_horizontal("first_seen", "first_paid"))
        .drop("first_paid")
    )
    return Simulation(payments, people, wallets)
