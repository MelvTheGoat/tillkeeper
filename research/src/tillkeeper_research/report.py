"""Write result files as tables inside the docs, so that a page can never differ from a result."""

import json
import re
import tomllib
from collections.abc import Callable, Iterable, Mapping
from importlib.resources import files
from pathlib import Path
from typing import Any

from tillkeeper_research.acb import KINDS, PAPER, PAPER_HONEST, PAPER_LOSS

type Table = str
PAGES = ("README.md", "docs/data.md", "docs/simulator.md", "docs/benchmarks.md", "docs/models.md")
_PLACE = re.compile(r"(<!-- table: ([a-z-]+) -->\n).*?(<!-- end -->)", re.DOTALL)
_NAMES = {"base": "Base", "polygon": "Polygon"}


def write_pages(root: Path) -> None:
    """Put the newest numbers into every page that shows some."""
    tables = write_tables(root / "results")
    for name in PAGES:
        page = root / name
        page.write_text(fill(page.read_text(), tables))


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
    return name.replace("_", " ").capitalize()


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


def _share(value: float) -> str:
    """Write a share that may be very small."""
    return f"{number(value * 100)}%"


def write_tables(folder: Path) -> dict[str, Table]:
    """Make every table from the result files."""
    payments = json.loads((folder / "payments.json").read_text())
    checks = json.loads((folder / "payments_check.json").read_text())
    return (
        _simulator(folder)
        | _benchmarks(folder)
        | _models(folder)
        | {
            "base-steps": _steps(payments, "base"),
            "polygon-steps": _steps(payments, "polygon"),
            "fed-choices": _choices(payments),
            "payment-spreads": _spreads(payments),
            "payment-checks": _checks(payments, checks),
        }
    )
