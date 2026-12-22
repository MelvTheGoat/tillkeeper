"""Write docs/results.md: every chart of the website as a table, weak spots included."""

from collections.abc import Mapping, Sequence
from typing import Any

PARTS = (
    (
        "What it catches",
        ("benchmark", "benchmark-types", "parts", "simulated-types", "new-attacks", "learning"),
    ),
    ("With real AI agents", ("live-market", "live-bank")),
    ("What it saves", ("caught-by-size", "net-saving")),
    ("Forecasts and slow drains", ("forecast-error", "forecast-range", "slow-drain")),
)
"""The website shows the same parts in the same order."""
KINDS = {
    "benchmark": "Benchmark: attacks that others made up",
    "simulated": "Simulated: our own simulator",
    "test-chain": "Real AI models, made-up shops and made-up money",
}
HEAD = (
    "# Results\n\n"
    "<!-- A script writes this whole page from the files in results/. Do not change it by hand. -->"
    "\n\nEverything we measured, weak spots included. The website shows the same numbers as charts."
    "\n\nNo company publishes real, labelled theft from paying agents. So nothing here shows how"
    " often real agents are robbed, or what Tillkeeper would have saved a real company. Each table"
    " says where its numbers come from.\n\nThe numbers in brackets are the 95% range. If we tried"
    " again with other cases, about 95 of 100 such ranges would hold the true number.\n\n"
    "`make results` works out all of it again.\n"
)


def write_page(charts: Sequence[Mapping[str, Any]], speed: str) -> str:
    """Write the page. `speed` is the table of the load test."""
    by_name = {chart["id"]: chart for chart in charts}
    unknown = set(by_name) - {name for _, names in PARTS for name in names}
    if unknown:
        raise ValueError(f"no place on the page for {sorted(unknown)}")
    page = [HEAD]
    for title, names in PARTS:
        shown = [_part(by_name[name]) for name in names if name in by_name]
        page += [f"## {title}\n", *shown] if shown else []
    page += ["## Speed\n", f"[How we measured it](service.md#how-fast-it-is).\n\n{speed}"]
    return "\n".join(page)


def _part(chart: Mapping[str, Any]) -> str:
    rows = [["", *chart["series"]], ["---", *["---:"] * len(chart["series"])]]
    rows += [
        [row["name"], *(_cell(value, chart["unit"]) for value in row["values"])]
        for row in chart["rows"]
    ]
    lines = [
        f"### {chart['title']}\n",
        f"*{KINDS[chart['kind']]}.* {chart['says']}\n",
        "\n".join(f"| {' | '.join(row)} |" for row in rows) + "\n",
    ]
    if chart["weak"]:
        lines.append(f"**Where it does badly:** {chart['weak']}\n")
    lines.append(f"[More about this]({chart['page']}.md)\n")
    return "\n".join(lines)


def _cell(value: Mapping[str, float] | None, unit: str) -> str:
    if value is None:
        return "-"
    text = _write(value["value"], unit)
    if "low" in value:
        text += f" ({_write(value['low'], unit)} to {_write(value['high'], unit)})"
    return text


def _write(value: float, unit: str) -> str:
    if unit == "share":
        return f"{value * 100:.0f}%"
    if unit == "usd":
        return f"{'-' if value < 0 else ''}${abs(value):,.2f}"
    return f"{value:.2f}"
