"""Measure the forecast, the budget warnings and the slow-drain test: results/forecast.json.

Run scripts/collect_payments.py first, for the part with public payments. All parts together take
about half an hour. Use --only to measure some of them again. The simulated worlds here were not
used to choose anything. The same seeds give the same numbers.
"""

import argparse
import json
from collections.abc import Mapping
from functools import reduce
from operator import add
from pathlib import Path
from statistics import median
from typing import Any

import polars as pl
from make_payee_facts import read_payments
from tillkeeper_research import drains, spending
from tillkeeper_research.clean import FEWEST_BUYERS
from tillkeeper_research.helpers import helpers
from tillkeeper_research.history import spread
from tillkeeper_research.numbers import share
from tillkeeper_research.payees import ANCHORS, find_anchors, payee_facts
from tillkeeper_research.report import write_pages
from tillkeeper_research.sim.run import Simulation
from tillkeeper_research.sim.settings import read_settings

from tillkeeper.contracts.policy import Warnings
from tillkeeper.risk.forecast import DAY, MONTH
from tillkeeper.risk.model import load_model
from tillkeeper.risk.trust import PublicFacts, cost_to_fake, trust_in

ROOT = Path(__file__).parent.parent
SEEDS = (81, 82, 83)
LIMITS = (30, 100, 365)
"""Days between false warnings for one agent, as an owner can set them."""
EXTRA = (0.0, 0.25, 0.5, 1.0, 2.0)
"""Extra spending, as a share of the usual spending of a day. 0 shows what happens by chance."""
MODEL_SEES = (1.0,)
NEW_AGENT_DAYS = (1, 3, 7)
REAL_FEWEST_DAYS = 12
"""Public wallets that paid on fewer days are left out. There is nothing to forecast."""
WARN_AT = (0.1, 0.25, Warnings().budget_chance)
PARTS = ("drain", "model", "forecast", "budget", "public")


def make_world(seed: int) -> Simulation:
    """Simulate agents that nobody attacks."""
    return drains.honest_world(seed, read_settings(ROOT / "results/payments.json"))


def drains_in(seed: int) -> dict[str, Any]:
    """Add drains to one world."""
    world = make_world(seed)
    last = int(world.payments["at"].to_list()[-1] // drains.DAY)
    found: dict[str, Any] = {"honest": drains.daily(world.payments, last), "over_limit": {}}
    found |= {"spent": {}, "starts": {}}
    for extra in EXTRA:
        drained = drains.add_drains(world, seed, extra)
        spent = drains.daily(drained.world.payments, last)
        found["spent"][extra], found["starts"][extra] = spent, drained.starts
        found["over_limit"][extra] = drains.over_daily_limit(drained, spent)
    return found


def model_in(seed: int) -> dict[float, Any]:
    """Let the risk model judge every payment of a drained world. This takes minutes."""
    world, model = make_world(seed), load_model()
    return {
        extra: drains.stopped_by_model(drains.add_drains(world, seed, extra), model)
        for extra in MODEL_SEES
    }


def forecasts_in(seed: int) -> dict[str, Any]:
    """Try forecasts at random moments, and for new agents."""
    world = make_world(seed)
    agents = spending.hourly(world.payments.filter("settled"))
    owner = dict(world.agents.select("agent", "owner").iter_rows())
    return {
        "ahead": spending.try_forecasts(agents, (1, DAY, MONTH), seed=seed, fewest_days=7, tries=4),
        "new": {days: spending.try_new_agents(agents, owner, days) for days in NEW_AGENT_DAYS},
    }


def budgets_in(seed: int) -> dict[int, Any]:
    """Follow budgets until they run out. This takes minutes."""
    agents = spending.hourly(make_world(seed).payments.filter("settled"))
    return {w: spending.follow_budgets(agents, w * DAY, WARN_AT, seed=seed) for w in (1, 30)}


def together(parts: list[dict[str, float | int]]) -> dict[str, float | int]:
    """Put shares from several worlds together."""
    whole = sum(int(part["of"]) for part in parts)
    return share(sum(round(part.get("share", 0) * part["of"]) for part in parts), whole)


def drain_report(worlds: Mapping[int, dict[str, Any]]) -> dict[str, Any]:
    """Compare our test with a weekly rule, the owner's limits and the risk model."""

    def merged(name: str, extra: float | None = None) -> dict[str, Any]:
        found: dict[str, Any] = {}
        for seed, world in worlds.items():
            part = world[name] if extra is None else world[name][extra]
            found |= {f"{seed}/{agent}": value for agent, value in part.items()}
        return found

    honest = merged("honest")
    report: dict[str, Any] = {"agents": len(honest), "lasts_days": drains.LASTS, "limits": []}
    for limit in LIMITS:
        ours = drains.our_test(limit)
        warnings, days = drains.false_warnings(ours, honest)
        times = drains.same_rate_rule(honest, warnings)
        rule = drains.weekly_rule(times)
        report["limits"].append(
            {
                "limit": limit,
                "days_watched": days,
                "false_warnings": warnings,
                "days_for_each_false_warning": round(days / max(1, warnings)),
                "weekly_rule_times": round(times, 2),
                "weekly_rule_false_warnings": drains.false_warnings(rule, honest)[0],
                "drains": [
                    {
                        "extra": extra,
                        "ours": drains.found_after(
                            ours, merged("spent", extra), merged("starts", extra)
                        ),
                        "weekly_rule": drains.found_after(
                            rule, merged("spent", extra), merged("starts", extra)
                        ),
                    }
                    for extra in EXTRA
                ],
            }
        )
    each = list(worlds.values())
    report["over_daily_limit"] = [
        {"extra": extra} | together([world["over_limit"][extra] for world in each])
        for extra in EXTRA
    ]
    return report


def model_report(each: list[dict[float, Any]]) -> list[dict[str, Any]]:
    """Say what the risk model does about a drain."""
    names = ("extra_payments_stopped", "honest_payments_stopped")
    return [
        {"extra": extra} | {name: together([one[extra][name] for one in each]) for name in names}
        for extra in MODEL_SEES
    ]


def forecast_report(each: list[dict[str, Any]]) -> dict[str, Any]:
    """Put the forecasts for simulated agents together."""
    return {
        "hours": {
            hours: reduce(add, [one["ahead"][hours] for one in each]).show()
            for hours in (1, DAY, MONTH)
        },
        "new_agents": [
            {"days": days}
            | {
                how: reduce(add, [one["new"][days][how] for one in each]).show()
                for how in ("alone", "borrowed")
            }
            for days in NEW_AGENT_DAYS
        ],
    }


def budget_report(each: list[dict[int, Any]]) -> list[dict[str, Any]]:
    """Put the budget warnings together."""
    return [
        {
            "window_days": window,
            "rules": {
                rule: reduce(add, [one[window][0][rule] for one in each]).show()
                for rule in each[0][window][0]
            },
        }
        | reduce(add, [one[window][1] for one in each]).show()
        for window in (1, 30)
    ]


def public_report(payments: pl.DataFrame) -> dict[str, Any]:
    """Try the forecast on public wallets. We do not know which of them are agents."""
    busy = payments.group_by("payer").agg(days=(pl.col("time") // 86400).n_unique())
    busy = busy.filter(pl.col("days") >= REAL_FEWEST_DAYS)
    kept = payments.join(busy.select("payer"), on="payer", how="semi")
    wallets = spending.hourly(kept, at="time", who="payer")
    ahead = (1, DAY, 7 * DAY)
    found = spending.try_forecasts(wallets, ahead, seed=1, fewest_days=7, tries=2)
    return {
        "wallets": len(wallets),
        "fewest_days": REAL_FEWEST_DAYS,
        "hours": {hours: errors.show() for hours, errors in found.items()},
    }


def trust_report(payments: pl.DataFrame) -> dict[str, Any]:
    """Show the spread of scores over real sellers, and what a fake score costs."""
    anchors = find_anchors(payments)
    facts = payee_facts(payments, anchors).with_columns(
        age_days=(pl.col("until") - pl.col("first_seen")).dt.total_seconds() / 86400
    )
    names = ("age_days", "buyers", "careful_buyers", "same_price_share")
    scores = pl.Series(
        [trust_in(PublicFacts(**row)).score for row in facts.select(names).iter_rows(named=True)]
    )
    many = facts["buyers"] >= FEWEST_BUYERS
    buyers = facts.filter(pl.col("payee").is_in(anchors))["buyers"].to_list()
    fakes = PublicFacts(age_days=365, buyers=1000, careful_buyers=0, same_price_share=1)
    return {
        "sellers": len(facts),
        "sellers_with_many_buyers": int(many.sum()),
        "score": spread(scores),
        "score_with_many_buyers": spread(scores.filter(many)),
        "careful_buyers_with_many_buyers": spread(facts["careful_buyers"].filter(many)),
        "anchors": ANCHORS,
        "middle_anchor_buyers": median(buyers),
        "fewest_anchor_buyers": min(buyers),
        "unknown": trust_in(None).score,
        "thousand_fake_buyers": trust_in(fakes).score,
        "cost_to_fake": [{"score": s, "usdc": round(cost_to_fake(s), 2)} for s in (50, 80, 95)],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", choices=PARTS, default=PARTS, help="skip the others")
    parts: list[str] = parser.parse_args().only
    file = ROOT / "results/forecast.json"
    results = json.loads(file.read_text()) if file.exists() else {}
    results["seeds"] = SEEDS
    with helpers() as pool:
        if "drain" in parts:
            worlds = dict(zip(SEEDS, pool.map(drains_in, SEEDS), strict=True))
            results["simulated_drain"] = drain_report(worlds)
        if "model" in parts:
            results["simulated_drain_model"] = model_report(list(pool.map(model_in, SEEDS)))
        if "forecast" in parts:
            results["simulated_forecast"] = forecast_report(list(pool.map(forecasts_in, SEEDS)))
        if "budget" in parts:
            results["simulated_budgets"] = budget_report(list(pool.map(budgets_in, SEEDS)))
    if "public" in parts:
        payments = read_payments()
        results["public_forecast"] = public_report(payments)
        results["public_trust"] = trust_report(payments)
    file.write_text(json.dumps(results, indent=2) + "\n")
    write_pages(ROOT)


if __name__ == "__main__":
    main()
