"""The commands of the command line tool that need the simulator or a benchmark.

They run on this machine, without the service. The numbers they show are simulated, or come from a
public benchmark, and say so.
"""

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from functools import cache
from itertools import count
from pathlib import Path
from typing import Any

from tillkeeper.contracts import Policy, Verdict
from tillkeeper.contracts.types import show_money
from tillkeeper.replay import OwnerDesk, Replay, when
from tillkeeper.risk.decide import costs_for
from tillkeeper.risk.model import load_model
from tillkeeper.service.rules import LIMITS, RULES
from tillkeeper_research import acb, bench
from tillkeeper_research.money import loss_of
from tillkeeper_research.sim import judge
from tillkeeper_research.sim.attacks import ATTACKS
from tillkeeper_research.sim.run import Simulation, simulate
from tillkeeper_research.sim.settings import read_settings
from tillkeeper_research.sim.world import USDC

ROOT = Path(__file__).parents[3]
KINDS = tuple(ATTACKS)
ANSWERS_AFTER = timedelta(minutes=10)


@cache
def _world(seed: int, agents: int, days: int) -> Simulation:
    settings = read_settings(ROOT / "results/payments.json")
    return simulate(seed, settings, agents=agents, days=days)


def simulated(seed: int, agents: int, days: int) -> Iterator[dict[str, Any]]:
    """Make up payments, in the format that `tillkeeper replay` reads without a mapping."""
    for row in _world(seed, agents, days).payments.iter_rows(named=True):
        made = {
            "at": when(row["at"]).isoformat(timespec="milliseconds"),
            "agent": f"{row['owner']}.{row['agent']}",
            "payee": row["payee"],
            "amount": show_money(Decimal(row["units"]) / USDC),
            "currency": "USDC",
            "resource": row["resource"],
            "task": row["task"],
            "quoted_amount": _quote(row["quoted"]),
            "payee_name": row["payee_name"],
            "note": row["note"],
            "retry_key": row["retry_key"],
            "settled": row["settled"],
            "bad": row["attack"] != "",
            "attack": row["attack"] or None,
        }
        yield {name: value for name, value in made.items() if value is not None}


def _quote(units: int | None) -> str | None:
    return None if units is None else show_money(Decimal(units) / USDC)


def run_attack(kind: str, seed: int, policy: Policy | None = None) -> dict[str, Any]:
    """Let one simulated attack loose on one agent, and return each payment with its answer.

    Without a policy, the limits are the ones that the simulator gave to the owner of the agent.
    """
    for world_seed in count(seed):
        world = _world(world_seed, 30, 40)
        hits = world.payments.filter(attack=kind)
        if len(hits):
            break
    first = hits.row(0, named=True)
    name, agent = first["attack_id"], first["agent"]
    mine = world.payments.filter(owner=first["owner"])
    policy = policy or judge.policies(world.agents)[first["owner"]]
    bad = False
    keeper = Replay(
        first["owner"],
        policy,
        person=lambda _: not bad,
        answers_after=ANSWERS_AFTER,
        desk=OwnerDesk(load_model(), policy),
        costs=costs_for(policy),
    )
    rows, tried, lost = [], 0.0, 0.0
    end = hits.filter(attack_id=name)["at"].max()
    for past, row in zip(judge.past_payments(mine), mine.iter_rows(named=True), strict=True):
        if row["at"] > end:
            break
        bad = row["attack"] != ""
        answer = keeper.ask(past)
        if row["attack_id"] == name:
            tried += loss_of(row)
            lost += loss_of(row) if answer.paid else 0.0
        if row["agent"] == agent and row["at"] >= first["at"]:
            rows.append(
                {
                    "at": past.at.isoformat(timespec="seconds"),
                    "payee": row["payee"],
                    "amount": show_money(Decimal(row["units"]) / USDC),
                    "attack": bad,
                    "decision": answer.verdict.value,
                    "reason": answer.reasons[0].text if answer.reasons else "",
                }
            )
    stopped = [n for n, r in enumerate(rows, 1) if r["attack"] and r["decision"] != Verdict.ALLOW]
    return {
        "label": "Simulated",
        "attack": kind,
        "seed": world_seed,
        "payments": rows,
        "first_stopped": stopped[0] if stopped else None,
        "attacker_wanted": round(tried, 4),
        "attacker_got": round(lost, 4),
    }


def benchmark() -> dict[str, Any]:
    """Run the public benchmark ACB with limits only, and with all exact rules."""
    folder = ROOT / "data/acb"
    if not folder.exists():
        raise FileNotFoundError("Run `uv run python scripts/download_benchmarks.py` first.")
    training = [s for s in acb.read_sessions(folder, "train") if s.group == "honest"]
    test = acb.read_sessions(folder, "test")
    found: dict[str, Any] = {"label": "Benchmark: ACB, test part"}
    for name, rules in {"limits": LIMITS, "rules": RULES}.items():
        policies = bench.fit_policies(training, rules)
        found[name] = bench.score(bench.by_rules(policies, rules), test)
    return found
