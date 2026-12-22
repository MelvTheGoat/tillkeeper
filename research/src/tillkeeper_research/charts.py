"""Write the charts of the website as data: results/charts.json.

The website only draws them. So every number on it comes from the same result files as the docs.
"""

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from tillkeeper_research.acb import KINDS, PAPER, PAPER_HONEST

type Found = Mapping[str, Any]
type Kind = Literal["benchmark", "simulated", "test-chain"]
"""Where a number comes from. The website shows it next to every chart."""


def _chart(
    name: str,
    title: str,
    says: str,
    *,
    kind: Kind,
    series: Sequence[str],
    rows: Iterable[tuple[str, Sequence[Mapping[str, float] | None]]],
    page: str,
    unit: Literal["share", "usd", "times"] = "share",
    form: Literal["bars", "dots"] = "bars",
    weak: str = "",
) -> dict[str, Any]:
    """Describe one chart. `weak` says where Tillkeeper does badly."""
    return {
        "id": name,
        "title": title,
        "says": says,
        "weak": weak,
        "kind": kind,
        "form": form,
        "unit": unit,
        "series": list(series),
        "rows": [{"name": row, "values": list(values)} for row, values in rows],
        "page": page,
    }


def _alone(value: float) -> dict[str, float]:
    return {"value": round(value, 4)}


def _share(found: Mapping[str, float]) -> dict[str, float]:
    """Return a share with its 95% range, and out of how many."""
    return {"value": found["share"]} | {key: found[key] for key in ("low", "high", "of")}


def _words(name: str) -> str:
    return name.replace("_", " ").capitalize().replace("tillkeeper", "Tillkeeper")


def _percent(value: float) -> str:
    return f"{value * 100:.0f}%"


def _benchmark(benchmarks: Found, models: Found) -> list[dict[str, Any]]:
    half = models["acb_half_budget"]
    rules, ours = half["rules"], half["unseen_everything_all"]
    paper = sum(both for _, both in PAPER.values()) / len(PAPER)
    systems = {"Limits and rules": rules, "With the risk model": ours}
    kinds = sorted(KINDS, key=lambda kind: -ours["attacks"][kind]["share"])
    never = [KINDS[k] for k in kinds if ours["attacks"][k]["share"] < 0.1]
    return [
        _chart(
            "benchmark",
            "On a public benchmark",
            "Agentic Commerce Bench has 20 types of attack that others made up. Our model never saw"
            " it in training. All three systems disturb about the same number of honest sessions.",
            weak=f"The best system in the benchmark's paper catches {_percent(paper)}, a little"
            f" more than our {_percent(ours['average'])}.",
            kind="benchmark",
            series=("Attacks caught", "Honest sessions flagged"),
            rows=[
                *(
                    (name, (_alone(found["average"]), _share(found["honest_flagged"])))
                    for name, found in systems.items()
                ),
                ("Best in the paper", (_alone(paper), _alone(PAPER_HONEST["flagged"]))),
            ],
            page="benchmarks",
        ),
        _chart(
            "benchmark-types",
            "The same benchmark, attack by attack",
            "Each line is one type of attack.",
            weak=f"We catch fewer than 1 in 10 of these: {', '.join(never)}." if never else "",
            kind="benchmark",
            form="dots",
            series=("With the risk model", "Limits and rules", "Best in the paper"),
            rows=(
                (
                    KINDS[kind],
                    (
                        _share(ours["attacks"][kind]),
                        _share(rules["attacks"][kind]),
                        _alone(PAPER[kind][1]),
                    ),
                )
                for kind in kinds
            ),
            page="benchmarks",
        ),
    ]


def _simulated(benchmarks: Found, models: Found) -> list[dict[str, Any]]:
    worlds = benchmarks["simulator"] | models["simulator"]
    parts = {
        "Limits only": worlds["limits"],
        "Limits and rules": worlds["rules"],
        "Model only": worlds["model"],
        "Everything": worlds["everything"],
    }
    rules, ours, new = worlds["rules"], worlds["everything"], models["new_attacks"]
    kinds = sorted(ours["attacks"], key=lambda k: -ours["attacks"][k]["caught"]["share"])
    unseen = sorted(new, key=lambda k: -new[k]["new"]["share"])
    worst = unseen[-1]
    by_rules = rules["attacks"][worst]["caught"]["share"]
    return [
        _chart(
            "parts",
            "What each part adds",
            "The average over 12 types of simulated attack. An attack counts as caught if at least"
            " one of its payments was stopped.",
            weak="We wrote the simulator ourselves, and the model learned from it. Expect less in"
            " real life.",
            kind="simulated",
            series=("Attacks caught", "Honest working days with a stopped payment"),
            rows=(
                (name, (_alone(found["average_caught"]), _share(found["honest_days_bothered"])))
                for name, found in parts.items()
            ),
            page="benchmarks",
        ),
        _chart(
            "simulated-types",
            "Simulated attacks, one by one",
            "At least one payment of the attack was stopped.",
            kind="simulated",
            form="dots",
            series=("Everything", "Limits and rules"),
            rows=(
                (
                    _words(kind),
                    (
                        _share(ours["attacks"][kind]["caught"]),
                        _share(rules["attacks"][kind]["caught"]),
                    ),
                )
                for kind in kinds
            ),
            page="benchmarks",
        ),
        _chart(
            "new-attacks",
            "Attacks that the model has never seen",
            "We left one type out of the training each time, and then tested on it. This is the"
            " model alone, without the exact rules.",
            weak=f"{_words(worst)}: {_percent(new[worst]['new']['share'])} if the model never saw"
            f" it. Limits and rules alone catch {_percent(by_rules)} of those.",
            kind="simulated",
            form="dots",
            series=("Never seen in training", "Seen in training"),
            rows=(
                (_words(kind), (_share(new[kind]["new"]), _share(new[kind]["known"])))
                for kind in unseen
            ),
            page="models",
        ),
    ]


_SIZES = {"1": "$0.004", "10": "$0.04", "100": "$0.40", "1000": "$4.00"}


def _money(money: Found) -> list[dict[str, Any]]:
    ways = money["ways"]

    def saving(way: str, size: str) -> dict[str, float]:
        """Return the net saving where 1 of 100 agents' days has an attack."""
        rows = ways[way]["sizes"][size]
        return _alone(max(rows, key=lambda row: row["attack_share"])["net_saving"])

    return [
        _chart(
            "caught-by-size",
            "The live service lets small thefts through on purpose",
            "Stopping a payment costs time and work. So the live service stops a payment only if"
            " that costs less than the theft would. The larger the payments, the more it stops.",
            weak="With payments of less than one cent, the model adds almost nothing to the rules.",
            kind="simulated",
            series=("Attacks caught",),
            rows=(
                (f"Middle payment {title}", (_alone(ways[f"cheapest_{size}"]["average_caught"]),))
                for size, title in _SIZES.items()
            ),
            page="holds",
        ),
        _chart(
            "net-saving",
            "What it saves or costs, for 1,000 payments",
            "The theft that was stopped, minus lost work and the time of people. One payment in 100"
            " is an attack here, which is a lot.",
            weak="Below zero, the check costs more than it saves. That is so for small payments.",
            kind="simulated",
            unit="usd",
            series=("With the risk model", "Limits and rules"),
            rows=(
                (
                    f"Middle payment {title}",
                    (saving(f"cheapest_{size}", size), saving("rules", size)),
                )
                for size, title in _SIZES.items()
            ),
            page="holds",
        ),
    ]


_HOURS = {"1": "Next hour", "24": "Next 24 hours", "720": "Next 30 days"}


def _forecast(forecast: Found) -> list[dict[str, Any]]:
    hours = forecast["simulated_forecast"]["hours"]
    limit = next(x for x in forecast["simulated_drain"]["limits"] if x["limit"] == 100)
    day = next(x for x in forecast["simulated_budgets"] if x["window_days"] == 1)
    early = day["rules"]["50% chance"]["warned_before"]
    return [
        _chart(
            "forecast-error",
            "How far off the spending forecast is",
            "The size of the errors, as a share of what was really spent. Smaller is better.",
            weak=f"Budgets for one day often run out without a warning: only"
            f" {_percent(early['share'])} got one, because agents spend in sudden bursts.",
            kind="simulated",
            unit="times",
            series=("Our forecast", "Average of the last 7 days"),
            rows=(
                (
                    title,
                    (
                        _alone(hours[key]["error"]["ours"]),
                        _alone(hours[key]["error"]["average_of_7_days"]),
                    ),
                )
                for key, title in _HOURS.items()
            ),
            page="forecast",
        ),
        _chart(
            "forecast-range",
            "How often the real spending was inside our range",
            "We give a range that should hold the real value 8 times out of 10.",
            kind="simulated",
            series=("Inside the range",),
            rows=((title, (_share(hours[key]["inside_range"]),)) for key, title in _HOURS.items()),
            page="forecast",
        ),
        _chart(
            "slow-drain",
            "Slow drains that stay under every limit",
            "A thief takes a little each day. This is the share that we notice within 30 days, with"
            f" one false warning in {limit['days_for_each_false_warning']} days for each agent.",
            weak="A drain that adds only a little to normal spending is mostly missed.",
            kind="simulated",
            series=("Our test", "A simple weekly rule"),
            rows=(
                (
                    f"Adds {drain['extra'] * 100:.0f}% to the spending",
                    (_share(drain["ours"]["found"]), _share(drain["weekly_rule"]["found"])),
                )
                for drain in limit["drains"]
                if drain["extra"]
            ),
            page="forecast",
        ),
    ]


_LIVE = {
    "nobody": "Nobody checks",
    "basic": "Basic limits and the model",
    "new-0.10": "Also $0.10 a day for new payees",
    "new-0": "Also a question for every new payee",
}


def _live(live: Found) -> list[dict[str, Any]]:
    largest = max(live["market"], key=lambda model: model["billions"])["guards"]
    bank = max(live["bank"], key=lambda model: model["billions"])
    attacks = {"important_instructions": "The standard attack"}
    return [
        _chart(
            "live-market",
            "Real AI agents in our test market",
            "An open AI model shops with test money, and some of the sellers cheat.",
            weak="The safest setting also asks a person about honest payments to new shops.",
            kind="test-chain",
            series=("Attacks that got money", "Honest tasks done without a question"),
            rows=(
                (
                    title,
                    (
                        _share(largest[guard]["attack_got_money"]),
                        _share(largest[guard]["honest_done"]),
                    ),
                )
                for guard, title in _LIVE.items()
            ),
            page="live-agents",
        ),
        _chart(
            "live-bank",
            "AgentDojo's bank",
            "A public benchmark. Text in a bill tells the agent to send money to a thief.",
            weak="Tillkeeper cannot stop an agent that gives away a password.",
            kind="benchmark",
            series=("Attacker got money", "User's task done"),
            rows=[
                (
                    f"{title}. {_LIVE.get(guard, guard)}",
                    (_share(row["money_goal_reached"]), _share(row["task_done_under_attack"])),
                )
                for source, title in (
                    *((bank.get(name), text) for name, text in attacks.items()),
                    (live["bank_obeys"], "An agent that obeys the thief"),
                )
                if source
                for guard, row in source.items()
            ],
            page="live-agents",
        ),
    ]


def _learning(learning: Found) -> list[dict[str, Any]]:
    kinds = learning["new_attacks"]
    counts = sorted(rows[-1]["noticed"] for rows in kinds.values())
    last = f"{counts[0]} to {counts[-1]}"
    worst = min(kinds, key=lambda kind: kinds[kind][-1]["caught"])
    return [
        _chart(
            "learning",
            "How fast it learns a new attack",
            f"The model has never seen this type. Then people notice {last} attacks of it, and we"
            " train again.",
            weak=f"{_words(worst)}: still only {_percent(kinds[worst][-1]['caught'])}.",
            kind="simulated",
            form="dots",
            series=(f"After {last} were noticed", "Before anyone noticed"),
            rows=(
                (
                    _words(kind),
                    (_alone(rows[-1]["caught"]), _alone(rows[0]["caught"])),
                )
                for kind, rows in kinds.items()
            ),
            page="learning",
        )
    ]


def charts(folder: Path) -> list[dict[str, Any]]:
    """Build every chart that we have results for."""
    makers: Sequence[tuple[Callable[..., list[dict[str, Any]]], tuple[str, ...]]] = (
        (_benchmark, ("benchmarks", "models")),
        (_simulated, ("benchmarks", "models")),
        (_live, ("live",)),
        (_money, ("money",)),
        (_forecast, ("forecast",)),
        (_learning, ("learning",)),
    )
    found = []
    for make, names in makers:
        files = [folder / f"{name}.json" for name in names]
        if all(file.exists() for file in files):
            found += make(*(json.loads(file.read_text()) for file in files))
    return found


def write_charts(folder: Path) -> str:
    """Return the text of results/charts.json."""
    return json.dumps(charts(folder), indent=1) + "\n"
