"""Write result files as tables inside the docs, so that a page can never differ from a result."""

import json
import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

type Table = str
PAGES = ("docs/data.md",)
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


def write_tables(folder: Path) -> dict[str, Table]:
    """Make every table from the result files."""
    payments = json.loads((folder / "payments.json").read_text())
    checks = json.loads((folder / "payments_check.json").read_text())
    return {
        "base-steps": _steps(payments, "base"),
        "polygon-steps": _steps(payments, "polygon"),
        "fed-choices": _choices(payments),
        "payment-spreads": _spreads(payments),
        "payment-checks": _checks(payments, checks),
    }
