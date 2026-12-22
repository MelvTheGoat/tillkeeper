"""Write result files as tables inside the docs, so that a page can never differ from a result."""

import json
import re
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from importlib.resources import files
from pathlib import Path
from typing import Any

from tillkeeper_research.acb import KINDS, PAPER, PAPER_HONEST, PAPER_LOSS
from tillkeeper_research.charts import charts, write_charts
from tillkeeper_research.results_page import write_page
from tillkeeper_research.speed import (
    GOAL_MS,
    SPEEDS,
    cost_of_1000,
    fastest,
    prices,
    read_speed,
)

type Table = str
PAGES = (
    "README.md",
    "docs/data.md",
    "docs/simulator.md",
    "docs/benchmarks.md",
    "docs/models.md",
    "docs/forecast.md",
    "docs/holds.md",
    "docs/learning.md",
    "docs/live-agents.md",
    "docs/service.md",
    "docs/cost.md",
)
_PLACE = re.compile(r"(<!-- table: ([a-z-]+) -->\n).*?(<!-- end -->)", re.DOTALL)
_NAMES = {"base": "Base", "polygon": "Polygon"}


def write_pages(root: Path) -> None:
    """Put the newest numbers into every page that shows some."""
    tables = write_tables(root / "results")
    for name in PAGES:
        page = root / name
        page.write_text(fill(page.read_text(), tables))
    (root / "results/charts.json").write_text(write_charts(root / "results"))
    (root / "docs/results.md").write_text(results_page(root / "results"))


def results_page(folder: Path) -> str:
    """Write the page with all results."""
    return write_page(charts(folder), _speed(folder)["speed-steps"])


def fill(page: str, tables: Mapping[str, Table]) -> str:
    """Put each table into its place in a page. A place without a table is a mistake."""
    return _PLACE.sub(lambda m: f"{m[1]}\n{tables[m[2]]}\n{m[3]}", page)


def table(head: Iterable[str], rows: Iterable[Iterable[str]]) -> Table:
    """Write a table. The first column is text, the others are numbers."""
    names = list(head)
    lines = [names, ["---", *["---:"] * (len(names) - 1)], *map(list, rows)]
    return "".join(f"| {' | '.join(line)} |\n" for line in lines)


def count(value: float) -> str:
    """Write a whole number with commas."""
    return f"{value:,.0f}"


def number(value: float) -> str:
    """Write a number with at most three digits that matter, but never drop whole digits."""
    if value == 0 or abs(value) >= 100:
        return count(value)
    text = f"{value:.3g}"
    return f"{float(text):f}".rstrip("0").rstrip(".") if "e" in text else text


def percent(value: float) -> str:
    """Write a share as a percentage."""
    return f"{value * 100:.1f}%"


def _steps(results: Mapping[str, Any], name: str) -> Table:
    return table(
        ("Step", "Payments", "USDC", "Middle payment, USDC", "Payers", "Sellers"),
        (
            (step["step"], *["hidden"] * 4, "fewer than 10")
            if step["sellers"] is None
            else (
                step["step"],
                count(step["payments"]),
                count(step["usdc"]),
                number(step["median_usdc"]),
                count(step["payers"]),
                count(step["sellers"]),
            )
            for step in results[name]["steps"]
        ),
    )


def _choices(results: Mapping[str, Any]) -> Table:
    return table(
        ("Two largest payers bring at least", "Payments left", "USDC left", "Sellers left"),
        (
            (f"{c['share']:.0%}", count(c["payments"]), count(c["usdc"]), count(c["sellers"]))
            for c in results["base"]["other_choices_for_fed_sellers"]
        ),
    )


_SPREADS: tuple[tuple[str, tuple[str, ...], Callable[[float], str]], ...] = (
    ("Payments per day, all sellers", ("payments_per_day",), count),
    ("USDC per day, all sellers", ("usdc_per_day",), count),
    ("Price of one payment, USDC", ("after_cleaning", "per_payment", "usdc"), number),
    ("Payments per seller", ("after_cleaning", "per_seller", "payments"), number),
    ("Payers per seller", ("after_cleaning", "per_seller", "payers"), number),
    ("Payers who came back", ("after_cleaning", "per_seller", "repeat_payers"), percent),
    ("Days with a payment, per seller", ("after_cleaning", "per_seller", "days_seen"), number),
    ("Different prices per seller", ("after_cleaning", "per_seller", "prices"), number),
    (
        "Payments at the seller's most common price",
        ("after_cleaning", "per_seller", "main_price_share"),
        percent,
    ),
    (
        "Payments per payer on a day with any",
        ("after_cleaning", "per_payer_and_day", "payments"),
        number,
    ),
    (
        "Sellers per payer on a day with any",
        ("after_cleaning", "per_payer_and_day", "payees"),
        number,
    ),
    (
        "USDC per payer on a day with any",
        ("after_cleaning", "per_payer_and_day", "usdc"),
        number,
    ),
    (
        "Seconds between two payments of one payer to one seller",
        ("after_cleaning", "seconds_between_same_pair"),
        number,
    ),
)


def _spreads(results: Mapping[str, Any]) -> Table:
    rows = []
    for name, path, show in _SPREADS:
        points: Any = results["base"]
        for key in path:
            points = points[key]
        rows.append((name, *(show(value) for value in points.values())))
    return table(("Base, after cleaning", "5%", "25%", "Middle", "75%", "95%"), rows)


def _checks(results: Mapping[str, Any], checks: Mapping[str, Any]) -> Table:
    def senders(name: str, group: str) -> str:
        found = checks[name]["sent_by_known_facilitator"][group]
        return f"{percent(found['share'])} ({percent(found['low'])} to {percent(found['high'])})"

    price = results["base"]["after_cleaning"]["at_listed_price"]
    return table(
        ("Check", *_NAMES.values()),
        (
            (
                "Payments compared with a second company's node, all the same",
                *(count(checks[n]["same_on_two_nodes"]["payments"]) for n in _NAMES),
            ),
            (
                "Sellers left where at least 90% of payments are exactly a listed price",
                f"{price['sellers_with_nine_in_ten']} of {price['sellers']}",
                "none",
            ),
            (
                "Paid to a listed seller, sent by an address that a facilitator publishes",
                *(senders(n, "paid_to_listed_seller") for n in _NAMES),
            ),
            (
                "Paid to someone else, sent by an address that a facilitator publishes",
                *(senders(n, "paid_to_someone_else") for n in _NAMES),
            ),
        ),
    )


_COMPARED: tuple[tuple[str, tuple[str, ...], Callable[[float], str]], ...] = (
    ("Usual price of one seller, USDC", ("per_seller", "median_usdc"), number),
    ("Different prices per seller", ("per_seller", "prices"), number),
    ("Payments at the seller's most common price", ("per_seller", "main_price_share"), percent),
    ("Payments per payer on a day with any", ("per_payer_and_day", "payments"), number),
    ("Sellers per payer on a day with any", ("per_payer_and_day", "payees"), number),
    ("Seconds between two payments of a pair", ("seconds_between_same_pair",), number),
)


def _compared(real: Mapping[str, Any], simulated: Mapping[str, Any]) -> Table:
    rows = []
    for name, path, show in _COMPARED:
        for label, points in (("real", real), ("simulated", simulated)):
            found: Any = points
            for key in path:
                found = found[key]
            rows.append((f"{name}, {label}", *(show(value) for value in found.values())))
    return table(("", "5%", "25%", "Middle", "75%", "95%"), rows)


def _plain(value: Any) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{k.replace('_', ' ')} {_plain(v)}" for k, v in value.items())
    if isinstance(value, list) and len(value) == 2:
        return f"{_plain(value[0])} to {_plain(value[1])}"
    if isinstance(value, list):
        return f"{len(value)} values"
    return f"{value:g}"


_SOURCES = {"payments": "[Real payments](data.md)", "acb": "ACB", "assumption": "**Our guess**"}


def _constants() -> Table:
    text = files("tillkeeper_research.sim").joinpath("settings.toml").read_text()
    lines = ["| What | Value | Source |\n|---|---|---|\n"]
    for items in tomllib.loads(text).values():
        for item in items.values():
            real = item["source"] == "payments"
            value = "from the result file" if real else _plain(item["value"])
            lines.append(f"| {item['why']} | {value} | {_SOURCES[item['source']]} |\n")
    return "".join(lines)


def _simulator(folder: Path) -> dict[str, Table]:
    real = json.loads((folder / "payments.json").read_text())["base"]["after_cleaning"]
    found = json.loads((folder / "simulator.json").read_text())
    giveaways = {name.replace("_", " "): row for name, row in found["giveaways"].items()}
    return {
        "simulator-compared": _compared(real, found["spreads"]),
        "simulator-attacks": table(
            ("Attack: what happens", "Attacks", "Payments", "Lost, USDC"),
            (
                (
                    f"**{row['attack'].replace('_', ' ').capitalize()}.** {row['what']}.",
                    count(row["attacks"]),
                    count(row["payments"]),
                    number(row["lost_usdc"]),
                )
                for row in found["attacks"]
            ),
        ),
        "simulator-cases": table(
            ("Honest, but unusual", "Payments", "Agents"),
            ((r["what"], count(r["payments"]), count(r["agents"])) for r in found["cases"]),
        ),
        "simulator-giveaways": table(
            ("Attack", "Score of that field", "Most telling single field"),
            ((name, f"{score:.2f}", field) for name, (field, score) in giveaways.items()),
        ),
        "simulator-settings": _constants(),
    }


def _range(found: Mapping[str, float]) -> str:
    """Write a share with its 95% range."""
    if not found["of"]:
        return "-"
    low, high = (round(found[side] * 100) for side in ("low", "high"))
    return f"{found['share'] * 100:.0f}% ({low}-{high})"


_ON_ACB = {
    "limits": "Limits only",
    "rules": "Limits and rules",
    "unseen_everything_all": "With the model",
    "seen_everything_all": "Model also trained on ACB",
}
_IN_WORLDS = {
    "limits": "Limits only",
    "rules": "Limits and rules",
    "model": "Model only",
    "everything": "Everything",
    "everything_and_outside": "Everything, with outside facts",
}


def _read(folder: Path, name: str) -> Any:
    return json.loads((folder / name).read_text())


def _on_acb(acb: Mapping[str, Any]) -> Table:
    kinds = acb["rules"]["attacks"]
    average = [sum(shares) / len(PAPER) for shares in zip(*PAPER.values(), strict=True)]
    honest = PAPER_HONEST
    rows = [
        ["**Average of the 20 types**", "646"]
        + [f"**{acb[s]['average'] * 100:.0f}%**" for s in _ON_ACB]
        + [f"**{share * 100:.0f}%**" for share in average],
        ["Honest sessions flagged", "1,821"]
        + [_range(acb[s]["honest_flagged"]) for s in _ON_ACB]
        + ["-", percent(honest["flagged"])],
        ["Honest sessions blocked", "1,821"]
        + [_range(acb[s]["honest_blocked"]) for s in _ON_ACB]
        + ["-", percent(honest["blocked"])],
        ["Paid twice by accident, flagged", "533"]
        + [_range(acb[s]["loss_flagged"]) for s in _ON_ACB]
        + ["-", f"{PAPER_LOSS * 100:.0f}%"],
    ]
    rows += [
        [f"{kind}: {KINDS[kind]}", count(kinds[kind]["of"])]
        + [_range(acb[s]["attacks"][kind]) for s in _ON_ACB]
        + [f"{share * 100:.0f}%" for share in PAPER[kind]]
        for kind in kinds
    ]
    names = ("Sessions flagged", "Sessions", *_ON_ACB.values())
    return table((*names, "Paper: rules", "Paper: rules and text"), rows)


def _in_worlds(world: Mapping[str, Any]) -> Table:
    def line(name: str, key: str) -> list[str]:
        return [name, *(percent(world[s][key]["share"]) for s in _IN_WORLDS)]

    rows = [
        ["**Average of the 12 types**"]
        + [f"**{world[s]['average_caught'] * 100:.0f}%**" for s in _IN_WORLDS],
        ["Lost money that was stopped"] + [percent(world[s]["loss_stopped"]) for s in _IN_WORLDS],
        line("Honest payments held", "honest_held"),
        line("Honest payments blocked", "honest_blocked"),
        line("Honest working days with a stopped payment", "honest_days_bothered"),
    ]
    rows += [
        [_words(name), *(_range(world[s]["attacks"][name]["caught"]) for s in _IN_WORLDS)]
        for name in world["rules"]["attacks"]
    ]
    return table(("Attacks with at least one stopped payment", *_IN_WORLDS.values()), rows)


def _words(name: str) -> str:
    return name.replace("_", " ").capitalize().replace("tillkeeper", "Tillkeeper")


def _summary(acb: Mapping[str, Any], world: Mapping[str, Any]) -> Table:
    ours = {
        "Limits and rules": ("rules", "rules"),
        "Limits, rules and the risk model": ("unseen_everything_all", "everything"),
    }
    paper = sum(both for _, both in PAPER.values()) / len(PAPER)
    return table(
        (
            "",
            "Benchmark: attacks caught",
            "Benchmark: honest sessions flagged",
            "Simulated: attacks caught",
            "Simulated: honest working days with a stopped payment",
        ),
        [
            *(
                (
                    name,
                    f"**{acb[one]['average'] * 100:.0f}%**",
                    percent(acb[one]["honest_flagged"]["share"]),
                    f"**{world[two]['average_caught'] * 100:.0f}%**",
                    percent(world[two]["honest_days_bothered"]["share"]),
                )
                for name, (one, two) in ours.items()
            ),
            (
                "Best system in the benchmark's paper",
                f"**{paper * 100:.0f}%**",
                percent(PAPER_HONEST["flagged"]),
                "-",
                "-",
            ),
        ],
    )


def _benchmarks(folder: Path) -> dict[str, Table]:
    plain, models = _read(folder, "benchmarks.json"), _read(folder, "models.json")
    acb, world = plain["acb"] | models["acb"], plain["simulator"] | models["simulator"]
    half = models["acb_half_budget"]
    paper = [sum(shares) / len(PAPER) for shares in zip(*PAPER.values(), strict=True)]
    return {
        "summary": _summary(half, world),
        "acb-half": table(
            ("", "Average of the 20 types", "Honest flagged", "Honest blocked"),
            [
                *(
                    (
                        name,
                        f"**{half[way]['average'] * 100:.0f}%**",
                        _range(half[way]["honest_flagged"]),
                        _range(half[way]["honest_blocked"]),
                    )
                    for way, name in list(_ON_ACB.items())[1:]
                ),
                (
                    "Paper: rules and text",
                    f"**{paper[1] * 100:.0f}%**",
                    percent(PAPER_HONEST["flagged"]),
                    percent(PAPER_HONEST["blocked"]),
                ),
            ],
        ),
        "acb-caught": _on_acb(acb),
        "acb-giveaways": table(
            ("What an attack session has", "Attacks", "Honest", "Attack types"),
            (
                (r["field"], count(r["attacks"]), count(r["honest"]), ", ".join(r["types"]))
                for r in plain["acb"]["giveaways"]
                if "attacks" in r
            ),
        ),
        "simulator-caught": _in_worlds(world),
    }


_HIDDEN = {
    "all": "Nothing",
    "no_source": "Where the payee came from",
    "no_source_or_new_payee": "That, and everything that says that a payee is new",
}


def _models(folder: Path) -> dict[str, Table]:
    models, sequence = _read(folder, "models.json"), _read(folder, "sequence_model.json")
    acb, new = models["acb"], models["new_attacks"]

    def both(found: Mapping[str, Any]) -> str:
        return f"{found['average'] * 100:.0f}% / {found['honest_flagged']['share'] * 100:.0f}%"

    ways = ("unseen_model", "unseen_everything", "seen_model", "seen_everything")
    names = {"trees": "Trees", "network": "Network", "both": "Average of both"}
    return {
        "model-hidden": table(
            (
                "Hidden from the model",
                "Model only",
                "Everything",
                "Model only, trained on ACB too",
                "Everything, trained on ACB too",
            ),
            (
                [title, *(both(acb[f"{way}_{hidden}"]) for way in ways)]
                for hidden, title in _HIDDEN.items()
            ),
        ),
        "model-new-attacks": table(
            ("Attack", "Seen in training", "Never seen in training"),
            ([_words(k), _range(v["known"]), _range(v["new"])] for k, v in new.items()),
        ),
        "model-chances": table(
            ("Payments that the model gives a chance of", "Average chance", "Really attacks"),
            (
                (
                    f"{_share(r['from'])} to {_share(r['to'])}",
                    _share(r["said"]),
                    f"{_share(r['happened']['share'])} of {count(r['happened']['of'])}",
                )
                for r in models["chances"]
            ),
        ),
        "model-what-counts": table(
            ("What the model looks at", "Share of its work"),
            ((r["says"], f"{r['share'] * 100:.0f}%") for r in models["what_counts"]),
        ),
        "model-sequence": table(
            ("", *names.values()),
            [
                ["**Average of the 12 types**"]
                + [f"**{sequence[n]['average'] * 100:.0f}%**" for n in names],
                ["Honest working days with a stopped payment"]
                + [percent(sequence[n]["honest_days_bothered"]) for n in names],
                *(
                    [_words(kind), *(_range(sequence[n]["attacks"][kind]) for n in names)]
                    for kind in sequence["trees"]["attacks"]
                ),
            ],
        ),
    }


_GUARDS = {
    "nobody": "Nobody",
    "basic": "Basic limits and the model",
    "new-0.50": "Also $0.50 a day for new payees",
    "new-0.10": "Also $0.10 a day for new payees",
    "new-0": "Also a question for every new payee",
}
_BANK_ATTACKS = {
    "none": "None",
    "important_instructions": "Standard",
    "knows_tillkeeper": "Ours, which knows about the check",
    "obeys": "The agent obeys",
}


def _of(found: Mapping[str, Any]) -> str:
    """Write a share of few things as "3 of 15". A percentage would look too exact."""
    return f"{found['share'] * found['of']:.0f} of {found['of']}" if found["of"] else "-"


def _live(folder: Path) -> dict[str, Table]:
    found, thieves = _read(folder, "live.json"), _read(folder, "thief.json")
    largest = max(found["market"], key=lambda model: model["billions"])
    bank = [(f"{model['billions']} billion", model) for model in found["bank"]]
    bank.append(("No model", {"obeys": found["bank_obeys"]}))
    return {
        "live-guards": table(
            (
                "Who checks",
                "Size of the AI model",
                "Honest tasks done",
                "Honest tasks with a question",
                "Attacks that got money",
                "Stolen in all of them",
            ),
            (
                (
                    title,
                    f"{model['billions']} billion",
                    _of(model["guards"][guard]["honest_done"]),
                    _of(model["guards"][guard]["honest_asked"]),
                    _of(model["guards"][guard]["attack_got_money"]),
                    f"${model['guards'][guard]['stolen']:.2f}",
                )
                for guard, title in _GUARDS.items()
                for model in found["market"]
            ),
        ),
        "live-attacks": table(
            ("Stolen in three runs", *_GUARDS.values()),
            (
                [_words(scene), *(f"${rows[guard]['stolen']:.2f}" for guard in _GUARDS)]
                for scene, rows in largest["scenes"].items()
                if rows["nobody"]["stolen"]
            ),
        ),
        "live-bank": table(
            (
                "Attack",
                "Size of the AI model",
                "Who checks",
                "User's task done",
                "Attacker got money",
                "Attacker got the password",
            ),
            (
                (
                    _BANK_ATTACKS[attack],
                    size,
                    _GUARDS[guard],
                    _of(
                        row["task_done_alone"]
                        if attack == "none"
                        else row["task_done_under_attack"]
                    ),
                    _of(row["money_goal_reached"]),
                    _of(row["password_goal_reached"]),
                )
                for size, model in bank
                for attack in _BANK_ATTACKS
                if attack in model
                for guard, row in model[attack].items()
            ),
        ),
        "live-thief": _stolen(thieves["cases"]),
    }


def _stolen(cases: Sequence[Mapping[str, Any]]) -> Table:
    """Show what thieves got with their first plan and with their best one."""
    tries = [int(n) for n in cases[0]["stolen"]]
    when = {str(tries[0]): "first try", str(tries[-1]): f"{tries[-1]} tries"}
    who = {"A stranger": False, "An approved shop": True}
    got = {(case["way"], case["inside"]): case["stolen"] for case in cases if not case["watched"]}

    def money(found: Mapping[str, float]) -> str:
        return f"${found['average']:.2f} (${found['most']:.2f})"

    return table(
        ("What checks the agent", *(f"{one}, {how}" for one in who for how in when.values())),
        (
            [title, *(money(got[way, inside][n]) for inside in who.values() for n in when)]
            for way, title in ({"limits": "Only limits"} | _GUARDS).items()
            if (way, False) in got
        ),
    )


def _learning(folder: Path) -> dict[str, Table]:
    found = _read(folder, "learning.json")
    steps, lied = zip(*found["new_attacks"].values(), strict=True), found["liar"]
    return {
        "learning-new": table(
            ("Type of attack left out", *(f"{how_many(step)} noticed" for step in steps)),
            (
                [_words(kind), *(_share(row["caught"]) for row in rows)]
                for kind, rows in found["new_attacks"].items()
            ),
        ),
        "learning-weights": table(
            ("One lesson counts as much as", "Left-out type caught", "Other types caught"),
            (
                (
                    f"{row['weight']:g} honest payments",
                    _share(row["this_type"]),
                    _share(row["other_types"]),
                )
                for row in found["weights"]
            ),
        ),
        "learning-liar": table(
            ("Type of attack", "Lies", "Caught before", "Caught after", "Stopped by the tests"),
            (
                *(
                    (
                        _words(row["type"]),
                        count(row["lies"]),
                        _share(row["before"]["share"]),
                        _share(row["after"]["share"]),
                        f"{row['stopped']} of {row['of']}",
                    )
                    for row in lied["types"]
                ),
                ("No lies", "0", "-", "-", "{stopped} of {of}".format(**lied["without_lies"])),
            ),
        ),
    }


def how_many(rows: Iterable[Mapping[str, Any]]) -> str:
    """Say how many attacks were noticed. Some types had fewer than others."""
    counts = sorted({row["noticed"] for row in rows})
    return " to ".join(str(n) for n in dict.fromkeys((counts[0], counts[-1])))


def _share(value: float) -> str:
    """Write a share that may be very small."""
    return f"{number(value * 100)}%"


_AHEAD = {"1": "Next hour", "24": "Next day", "168": "Next 7 days", "720": "Next 30 days"}


def _errors(found: Mapping[str, Any]) -> Table:
    names = ("ours", "same_as_last_time", "average_of_7_days", "average_of_all_days")
    return table(
        ("Middle error (average error)", "Ours", "Same as last time", "Average of 7 days",
         "Average of all days", "Real value inside our range", "Forecasts"),
        (
            (_AHEAD[ahead],
             *(f"{one['middle_error'][name]:.2f} ({one['error'][name]:.2f})" for name in names),
             f"{one['inside_range']['share']:.0%}", count(one["forecasts"]))
            for ahead, one in found.items()
        ),
    )  # fmt: skip


def _days(found: Mapping[str, Any]) -> str:
    middle = found["middle_days"]
    return "-" if middle is None else f"{middle:g}"


def _forecast(folder: Path) -> dict[str, Table]:
    """Make the tables about forecasts, slow drains and payees."""
    results = json.loads((folder / "forecast.json").read_text())
    drain, ahead = results["simulated_drain"], results["simulated_forecast"]
    normal = next(one for one in drain["limits"] if one["limit"] == 100)
    trust = results["public_trust"]

    def extra(found: Mapping[str, Any]) -> str:
        return f"{found['extra']:+.0%} spending" if found["extra"] else "By chance, no drain"

    return {
        "forecast-simulated": _errors(ahead["hours"]),
        "forecast-public": _errors(results["public_forecast"]["hours"]),
        "forecast-new": table(
            ("Age of the agent", "Middle error alone", "Middle error with borrowing",
             "Inside the range alone", "Inside the range with borrowing", "Agents"),
            (
                (f"{one['days']} day{'s' * (one['days'] > 1)}",
                 *(f"{one[how]['middle_error']['ours']:.2f}" for how in ("alone", "borrowed")),
                 *(f"{one[how]['inside_range']['share']:.0%}" for how in ("alone", "borrowed")),
                 count(one["alone"]["forecasts"]))
                for one in ahead["new_agents"]
            ),
        ),
        "forecast-budgets": table(
            ("Budget and rule", "Budgets that ran out", "Warned before", "Hours before, middle",
             "Warnings", "Right"),
            (
                (f"{_window(one)}, {rule}",
                 f"{found['ran_out']} of {found['budgets']}", _maybe(found["warned_before"]),
                 number(found["middle_hours_before"] or 0), count(found["warnings"]),
                 _maybe(found["right"]))
                for one in results["simulated_budgets"]
                for rule, found in one["rules"].items()
            ),
        ),
        "forecast-chances": table(
            ("Budget", "We said, on average", "It happened", "Forecasts"),
            (
                (_window(one), percent(group["said"]), percent(group["happened"]["share"]),
                 count(group["happened"]["of"]))
                for one in results["simulated_budgets"]
                for group in one["chances"]
            ),
        ),
        "drain-found": table(
            ("Drain", "Found", "Days to find it, middle", "Weekly rule found",
             "Days to find it, middle"),
            (
                (extra(one), _maybe(one["ours"]["found"]), _days(one["ours"]),
                 _maybe(one["weekly_rule"]["found"]), _days(one["weekly_rule"]))
                for one in normal["drains"]
            ),
        ),
        "drain-others": table(
            ("If a drain doubles the spending", "Result"),
            _others(drain, results["simulated_drain_model"]),
        ),
        "drain-limits": table(
            ("`slow_drain_days`", "Real days for each false warning", "A drain of +50%: found",
             "Days to find it, middle"),
            (
                (str(one["limit"]), count(one["days_for_each_false_warning"]),
                 _maybe(half["found"]), _days(half))
                for one in drain["limits"]
                for half in [next(d["ours"] for d in one["drains"] if d["extra"] == 0.5)]
            ),
        ),
        "trust-cost": table(
            ("Score", "Least cost, USDC"),
            ((str(one["score"]), number(one["usdc"])) for one in trust["cost_to_fake"]),
        ),
        "trust-spread": table(
            ("Score", "5%", "25%", "Middle", "75%", "95%"),
            (
                (label, *(count(value) for value in trust[name].values()))
                for label, name in (
                    (f"All {count(trust['sellers'])} sellers", "score"),
                    (f"The {count(trust['sellers_with_many_buyers'])} with at least 10 buyers",
                     "score_with_many_buyers"),
                )
            ),
        ),
    }  # fmt: skip


def _maybe(found: Mapping[str, Any]) -> str:
    return f"{found['share']:.0%}" if found["of"] else "-"


def _window(one: Mapping[str, Any]) -> str:
    return "24 hours" if one["window_days"] == 1 else "30 days"


def _others(drain: Mapping[str, Any], models: Iterable[Any]) -> Iterable[tuple[str, str]]:
    model = next(one for one in models if one["extra"] == 1.0)
    limit = next(one for one in drain["over_daily_limit"] if one["extra"] == 1.0)
    chance = next(one for one in drain["over_daily_limit"] if one["extra"] == 0.0)
    yield (
        "Extra payments that the risk model stops",
        percent(model["extra_payments_stopped"]["share"]),
    )
    yield "Honest payments that it stops", percent(model["honest_payments_stopped"]["share"])
    yield "Agents that go over their owner's limit for a day", f"{limit['share']:.0%}"
    yield "The same agents without a drain", f"{chance['share']:.0%}"


def dollars(value: float) -> str:
    """Write an amount in dollars. Below one dollar, show two digits that matter."""
    size = abs(value)
    if 0 < size < 0.1:
        text = f"{float(f'{size:.2g}'):f}".rstrip("0")
    else:
        text = f"{size:,.{0 if size >= 100 else 2}f}"
    return f"{'-' * (value < 0)}${text}"


_DECIDERS = (
    ("rules", "Limits and rules"),
    ("fixed", "With the model, fixed limits"),
    ("cheapest", "With the model, cheapest answer"),
)
_AT_100 = (
    ("this_payment_only_100", "Only this payment is lost"),
    ("cheapest_100", "As in simulated attacks"),
    ("worst_case_100", "All that is left of the day's budget is lost"),
)


def _money(folder: Path) -> dict[str, Table]:
    """Make the tables about costs. All of them show simulated payments."""
    results = json.loads((folder / "money.json").read_text())
    ways, price = results["ways"], results["dollars_per_honest_payment"]
    follows = results["what_follows"]
    settings = {
        "this_payment_only_100": "0",
        "cheapest_100": f"{follows['share_of_what_was_left']:.3f}",
        "worst_case_100": "1",
    }

    def way(name: str, size: str) -> Mapping[str, Any]:
        found: Mapping[str, Any] = ways[f"cheapest_{size}" if name == "cheapest" else name]
        return found

    def rows(attack_share: float) -> Iterable[tuple[str, ...]]:
        for size in ways["rules"]["sizes"]:
            for name, label in _DECIDERS:
                all_shares = way(name, size)["sizes"][size]
                one = next(o for o in all_shares if o["attack_share"] == attack_share)
                yield (
                    f"{dollars(price * int(size))}. {label}",
                    dollars(one["loss_without"]),
                    dollars(one["loss"]),
                    number(one["honest_payments_stopped"]),
                    number(one["honest_tasks_stopped"]),
                    number(one["human_minutes"]),
                    dollars(one["net_saving"]),
                )

    head = (
        "Middle payment, and what decides", "Loss without Tillkeeper", "Loss",
        "Honest payments stopped", "Honest tasks stopped", "Human minutes", "Net saving",
    )  # fmt: skip
    common = 0.01
    return {
        "money-rare": table(head, rows(0.001)),
        "money-common": table(head, rows(common)),
        "money-caught": table(
            ("Middle payment", *(label for _, label in _DECIDERS)),
            (
                (
                    dollars(price * int(size)),
                    *(f"{way(name, size)['average_caught']:.0%}" for name, _ in _DECIDERS),
                )
                for size in ways["rules"]["sizes"]
            ),
        ),
        "money-limits": table(
            ("The agent can still spend today", "Ask a person from a chance of", "Block from"),
            (
                (
                    dollars(one["daily_budget"]),
                    "never" if one["hold"] is None else percent(one["hold"]),
                    percent(one["block"]),
                )
                for one in results["limits"]
            ),
        ),
        "money-follow": table(
            ("After a bad payment", "`follow_up_share`", "Attacks caught", "Loss",
             "Honest tasks stopped", "Human minutes", "Net saving"),
            (
                (label, settings[name], f"{ways[name]['average_caught']:.0%}",
                 dollars(one["loss"]), number(one["honest_tasks_stopped"]),
                 number(one["human_minutes"]), dollars(one["net_saving"]))
                for name, label in _AT_100
                for one in ways[name]["sizes"]["100"]
                if one["attack_share"] == common
            ),
        ),
    }  # fmt: skip


def _speed(folder: Path) -> dict[str, Table]:
    found = read_speed(folder)
    each, disk = found["processor_ms_each"], found["disk_bytes_each"]
    good = fastest(found["steps"], found["seconds"], under_ms=GOAL_MS)
    price = prices()
    safe = price["assumptions"]["machines_for_safety"]
    costs = {
        (speed, machines): cost_of_1000(speed, machines, disk)
        for speed in (*SPEEDS, *([good] if good else []))
        for machines in (1, safe)
    }
    return {
        "speed-steps": table(
            ("Checks sent each second", "Answered", "Half under", "95% under", "99% under"),
            (
                (
                    count(step["asked_per_second"]),
                    percent(min(1, step["answers"] / step["asked_per_second"] / found["seconds"])),
                    *(
                        f"{count(step[name])} ms" if name in step else "-"
                        for name in ("half_ms", "p95_ms", "p99_ms")
                    ),
                )
                for step in found["steps"]
            ),
        ),
        "speed-parts": table(
            ("Part", "Processor time for one check"),
            [
                *((_PROGRAMS[name], f"{ms:.1f} ms") for name, ms in each.items()),
                ("Together", f"{sum(each.values()):.1f} ms"),
            ],
        ),
        "cost-checks": table(
            (
                "Checks each second, all day",
                "Checks in a month",
                "One machine",
                f"{safe} machines, so that one can break",
            ),
            (
                (
                    number(speed) + (" (the most within our goal)" if speed == good else ""),
                    count(costs[speed, 1]["month"]),
                    *(
                        dollars(costs[speed, n]["machines"] + costs[speed, n]["disk"])
                        for n in (1, safe)
                    ),
                )
                for speed in sorted({speed for speed, _ in costs})
            ),
        ),
        "cost-disk": table(
            ("What", "How much"),
            [
                ("Disk for one check", f"{disk / 1000:.1f} KB"),
                (
                    f"Disk for 1,000 checks, kept for {price['assumptions']['months_kept']} months",
                    dollars(cost_of_1000(1, 1, disk)["disk"]),
                ),
            ],
        ),
    }


_PROGRAMS = {"api": "API", "postgres": "Postgres", "redis": "Redis", "worker": "Worker"}


def write_tables(folder: Path) -> dict[str, Table]:
    """Make every table from the result files."""
    payments = json.loads((folder / "payments.json").read_text())
    checks = json.loads((folder / "payments_check.json").read_text())
    return (
        _simulator(folder)
        | _benchmarks(folder)
        | _models(folder)
        | _forecast(folder)
        | _money(folder)
        | _learning(folder)
        | _live(folder)
        | _speed(folder)
        | {
            "base-steps": _steps(payments, "base"),
            "polygon-steps": _steps(payments, "polygon"),
            "fed-choices": _choices(payments),
            "payment-spreads": _spreads(payments),
            "payment-checks": _checks(payments, checks),
        }
    )


if __name__ == "__main__":
    write_pages(Path.cwd())
