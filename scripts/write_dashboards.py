"""Write the Grafana dashboards to monitoring/dashboards/.

Grafana wants long files with many settings that are always the same. Here we only say what is
different: the title, the question and the unit of each panel.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

OUT = Path(__file__).parent.parent / "monitoring/dashboards"
SOURCE = {"type": "prometheus", "uid": "tillkeeper"}
BLUE, ORANGE, AQUA, YELLOW = "#338ced", "#e76624", "#00a888", "#d28e05"
COLORS = {
    # An answer has the same colour everywhere. Red and green are kept for good and bad.
    **{"allow": BLUE, "hold": ORANGE, "block": AQUA},
    **{"approved": BLUE, "refused": AQUA, "unanswered": ORANGE},
    **{"USD spent": BLUE, "USD waiting": ORANGE, "USD stopped": AQUA, "USD set_aside": YELLOW},
    **{"half": BLUE, "95 of 100": ORANGE, "99 of 100": AQUA},
    **{"live model": BLUE, "silent model": ORANGE},
}
CHECKS = 'tillkeeper_request_seconds_count{path="/v1/checks"'
WIDTH, SMALL = 24, 4
"""The small ones stand in one row of six."""


@dataclass(frozen=True)
class Panel:
    """One number or one chart."""

    title: str
    says: str
    asks: str
    unit: str = "short"
    kind: str = "timeseries"
    names: str = "{{answer}}"
    """How to call each line."""
    bad_from: float | None = None
    """Show a warning colour from this value on."""
    width: int = 8
    decimals: int | None = None


def slow(share: float) -> str:
    """Ask for the time in which this share of the checks was answered."""
    return (
        f"histogram_quantile({share}, sum by (le)"
        ' (rate(tillkeeper_request_seconds_bucket{path="/v1/checks"}[5m])))'
    )


SERVICE = (
    Panel("Parts that answer", "Of 2: the API and the worker", "sum(up)", kind="stat", width=4),
    Panel("Checks each second", "", f"sum(rate({CHECKS}}}[5m]))", kind="stat", width=4, decimals=1),
    Panel(
        "Slowest 1 of 100",
        "Time to answer a check. The goal is 50 milliseconds",
        slow(0.99),
        "s",
        kind="stat",
        bad_from=0.25,
        width=4,
    ),
    Panel(
        "Checks that failed",
        "",
        f'sum(rate({CHECKS}, status=~"5.."}}[5m])) / sum(rate({CHECKS}}}[5m])) or vector(0)',
        "percentunit",
        kind="stat",
        bad_from=0.01,
        width=4,
    ),
    Panel(
        "Cost of 1,000 checks",
        "The price of all machines for an hour, shared by the checks of the last hour. Set"
        " TILLKEEPER_USD_PER_HOUR to see it",
        f"sum(tillkeeper_usd_per_hour) / sum(increase({CHECKS}}}[1h])) * 1000",
        "currencyUSD",
        kind="stat",
        width=4,
        decimals=4,
    ),
    Panel(
        "Database",
        "",
        "sum(tillkeeper_database_bytes)",
        "bytes",
        kind="stat",
        width=4,
    ),
    Panel(
        "Answers each second", "", "sum by (answer) (rate(tillkeeper_checks_total[5m]))", width=12
    ),
    Panel(
        "Time to answer a check",
        "Half of the checks are faster than the lowest line",
        "\n".join((slow(0.5), slow(0.95), slow(0.99))),
        "s",
        names="half\n95 of 100\n99 of 100",
        width=12,
    ),
    Panel(
        "Requests that failed or were refused",
        "Each second, by the code of the answer",
        'sum by (status) (rate(tillkeeper_request_seconds_count{status!~"2.."}[5m]))',
        names="{{status}}",
    ),
    Panel(
        "Time since each job last worked",
        "Some jobs run every few seconds, others once an hour",
        "time() - tillkeeper_job_last_run_timestamp_seconds",
        "s",
        kind="bargauge",
        names="{{work}}",
    ),
    Panel(
        "Can the worker reach it?",
        "",
        "tillkeeper_reachable",
        kind="yes or no",
        names="{{what}}",
    ),
)
MONEY = (
    Panel(
        "Spent in 24 hours",
        "",
        'sum(tillkeeper_money_last_day{state="spent"})',
        "currencyUSD",
        kind="stat",
        width=4,
    ),
    Panel(
        "Stopped in 24 hours",
        "Payments with the answer block. Some of them were honest",
        'sum(tillkeeper_money_last_day{state="stopped"}) or vector(0)',
        "currencyUSD",
        kind="stat",
        width=4,
    ),
    Panel(
        "Questions that wait",
        "For a person",
        "sum(tillkeeper_questions_waiting)",
        kind="stat",
        width=4,
    ),
    Panel(
        "Unsettled payment",
        "How late the oldest one is",
        "max(tillkeeper_unsettled_seconds)",
        "s",
        kind="stat",
        bad_from=1800,
        width=4,
    ),
    Panel(
        "Inside the forecast",
        "Share of days, in the last 7 days. The forecast aims at 80%",
        "max(tillkeeper_forecast_inside)",
        "percentunit",
        kind="stat",
        width=4,
    ),
    Panel(
        "Forecast error",
        "Sum of all errors, as a share of what was spent",
        "max(tillkeeper_forecast_error)",
        "percentunit",
        kind="stat",
        width=4,
    ),
    Panel(
        "Money in the last 24 hours",
        "In the currency of each owner. Set aside means that it may still be paid",
        "sum by (currency, state) (tillkeeper_money_last_day)",
        names="{{currency}} {{state}}",
        width=12,
    ),
    Panel(
        "Payments in the last 24 hours",
        "",
        "sum by (answer) (tillkeeper_payments_last_day)",
        width=12,
    ),
    Panel(
        "Why payments were stopped",
        "Main reasons in 24 hours",
        "topk(10, sum by (reason) (increase(tillkeeper_reasons_total[24h])))",
        kind="bargauge",
        names="{{reason}}",
        width=12,
        decimals=0,
    ),
    Panel(
        "What people said in the last 24 hours",
        "Many approved questions mean that we ask too often",
        "sum by (answer) (tillkeeper_questions_last_day)",
        width=12,
    ),
)
MODEL = (
    Panel(
        "Model that decides",
        "",
        "tillkeeper_live_model",
        kind="name",
        names="{{version}}",
        width=4,
    ),
    Panel(
        "Average chance",
        "Of a loss, in 24 hours, as the model sees it",
        "max(tillkeeper_model_chance)",
        "percentunit",
        kind="stat",
        width=4,
        decimals=2,
    ),
    Panel(
        "Times that it failed",
        "In 24 hours. Then only the rules decide",
        "sum(increase(tillkeeper_model_failures_total[24h])) or vector(0)",
        kind="stat",
        bad_from=1,
        width=4,
        decimals=0,
    ),
    Panel(
        "Wrong but paid",
        "Share of paid payments, from what people say about some picked by chance in 30 days",
        "max(tillkeeper_wrong_share)",
        "percentunit",
        kind="stat",
        bad_from=0.02,
        width=4,
        decimals=2,
    ),
    Panel(
        "Looked at",
        "Payments that people looked at in 30 days, picked by chance",
        "sum(tillkeeper_reviews)",
        kind="stat",
        width=4,
    ),
    Panel(
        "Largest change",
        "PSI against the four weeks before. Look closer above 0.1",
        "max(tillkeeper_drift)",
        kind="stat",
        bad_from=0.25,
        width=4,
        decimals=2,
    ),
    Panel(
        "Share of payments stopped",
        "By rules and the model together",
        'sum by (answer) (rate(tillkeeper_checks_total{answer!="allow"}[1h]))'
        " / ignoring (answer) group_left sum(rate(tillkeeper_checks_total[1h]))",
        "percentunit",
        width=12,
    ),
    Panel(
        "New model in silence",
        "Share of payments that each model would stop on its own, on the same payments",
        'max(tillkeeper_silent_model_stops{model="live"})\n'
        'max(tillkeeper_silent_model_stops{model="new"})',
        "percentunit",
        names="live model\nsilent model",
        width=12,
    ),
    Panel(
        "Numbers that changed most",
        "PSI against the four weeks before",
        "topk(10, tillkeeper_drift)",
        kind="bargauge",
        names="{{number}}",
        width=12,
        bad_from=0.25,
        decimals=2,
    ),
    Panel(
        "Largest change over time",
        "",
        "max(tillkeeper_drift)",
        names="largest PSI",
        width=12,
        decimals=2,
    ),
)
BOARDS: dict[str, tuple[str, Sequence[Panel]]] = {
    "service": ("Tillkeeper: service", SERVICE),
    "money": ("Tillkeeper: money", MONEY),
    "model": ("Tillkeeper: risk model", MODEL),
}


def panel(spec: Panel, number: int, x: int, y: int) -> dict[str, Any]:
    """Write one panel in Grafana's form."""
    height = 4 if spec.width == SMALL else 9
    steps: list[dict[str, Any]] = [{"color": BLUE, "value": None}]
    if spec.bad_from is not None:
        steps.append({"color": "red", "value": spec.bad_from})
    if spec.kind == "yes or no":
        steps = [{"color": "red", "value": None}, {"color": BLUE, "value": 1}]
    fixed = {"mode": "fixed", "fixedColor": BLUE}
    defaults: dict[str, Any] = {
        "unit": spec.unit,
        "color": fixed if spec.kind == "timeseries" else {"mode": "thresholds"},
        "thresholds": {"mode": "absolute", "steps": steps},
        "noValue": "no data yet",
    }
    if spec.decimals is not None:
        defaults["decimals"] = spec.decimals
    if spec.kind == "yes or no":
        words = {"0": {"text": "no"}, "1": {"text": "yes"}}
        defaults["mappings"] = [{"type": "value", "options": words}]
    if spec.kind == "bargauge":
        # Without this, a bar that is alone has no name.
        defaults["displayName"] = re.sub(r"{{(\w+)}}", r"${__field.labels.\1}", spec.names)
        defaults["min"] = 0
    if spec.kind == "timeseries":
        defaults["min"] = 0
        defaults["custom"] = {"lineWidth": 2, "fillOpacity": 0, "showPoints": "never"}
        if spec.bad_from is not None:
            defaults["custom"]["thresholdsStyle"] = {"mode": "line"}
    asks, names = spec.asks.split("\n"), spec.names.split("\n")
    names = names if len(names) == len(asks) else names * len(asks)
    instant = spec.kind != "timeseries"
    options: dict[str, dict[str, Any]] = {
        "timeseries": {
            "legend": {"displayMode": "list", "placement": "bottom"},
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
        "bargauge": {
            "displayMode": "basic",
            "orientation": "horizontal",
            "reduceOptions": {"calcs": ["lastNotNull"]},
            "namePlacement": "left",
        },
        "stat": {"graphMode": "none", "reduceOptions": {"calcs": ["lastNotNull"]}},
        "yes or no": {
            "graphMode": "none",
            "textMode": "value_and_name",
            "reduceOptions": {"calcs": ["lastNotNull"]},
        },
        "name": {
            "graphMode": "none",
            "textMode": "name",
            "reduceOptions": {"calcs": ["lastNotNull"]},
        },
    }
    return {
        "id": number,
        "type": spec.kind if spec.kind in ("timeseries", "bargauge") else "stat",
        "title": spec.title,
        "description": spec.says,
        "datasource": SOURCE,
        "gridPos": {"x": x, "y": y, "w": spec.width, "h": height},
        "fieldConfig": {
            "defaults": defaults,
            "overrides": [
                {
                    "matcher": {"id": "byName", "options": name},
                    "properties": [
                        {"id": "color", "value": {"mode": "fixed", "fixedColor": color}}
                    ],
                }
                for name, color in COLORS.items()
                if spec.kind == "timeseries"
            ],
        },
        "options": options[spec.kind],
        "targets": [
            {
                "refId": "ABC"[n],
                "datasource": SOURCE,
                "expr": ask,
                "legendFormat": name,
                "instant": instant,
                "range": not instant,
            }
            for n, (ask, name) in enumerate(zip(asks, names, strict=True))
        ],
    }


def board(name: str) -> str:
    """Write one dashboard as text, the same way every time."""
    title, specs = BOARDS[name]
    panels, x, y, row = [], 0, 0, 0
    for number, spec in enumerate(specs, 1):
        if x + spec.width > WIDTH:
            x, y = 0, y + row
        panels.append(panel(spec, number, x, y))
        x, row = x + spec.width, panels[-1]["gridPos"]["h"]
    data = {
        "uid": f"tillkeeper-{name}",
        "title": title,
        "tags": ["tillkeeper"],
        "timezone": "utc",
        "schemaVersion": 41,
        "refresh": "30s",
        "time": {"from": "now-24h", "to": "now"},
        "links": [
            {
                "type": "dashboards",
                "title": "Tillkeeper",
                "tags": ["tillkeeper"],
                "asDropdown": False,
            }
        ],
        "panels": panels,
    }
    return json.dumps(data, indent=1) + "\n"


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name in BOARDS:
        (OUT / f"{name}.json").write_text(board(name))
