"""Tables about speed, and what 1,000 checks cost on rented machines."""

import json
import tomllib
from collections.abc import Iterable, Mapping
from importlib.resources import files
from pathlib import Path
from typing import Any

HOURS_A_MONTH = 730
SPEEDS = (0.1, 2, 20)
"""Checks per second to work out a price for. 2 is all of x402 on two large networks."""
GOAL_MS = 50


def prices() -> dict[str, Any]:
    """Read the prices."""
    text = files("tillkeeper_research").joinpath("prices.toml").read_text(encoding="utf-8")
    return tomllib.loads(text)


def fastest(steps: Iterable[Mapping[str, Any]], seconds: int, *, under_ms: float) -> int:
    """Return the highest speed that kept 99 of 100 answers under this time, without an error."""
    good = 0
    for step in steps:
        answered_all = step["answers"] >= 0.99 * step["asked_per_second"] * seconds
        if step["wrong"] or not answered_all or step["p99_ms"] > under_ms:
            break
        good = step["asked_per_second"]
    return good


def cost_of_1000(per_second: float, machines: int, bytes_each: float) -> dict[str, float]:
    """Return what 1,000 checks cost at this speed: the machines, and the disk for the answers."""
    price = prices()
    month = per_second * 3600 * HOURS_A_MONTH
    kept_gb = month * price["assumptions"]["months_kept"] * bytes_each / 1e9
    computers = machines * price["machine"]["usd_per_hour"] * HOURS_A_MONTH
    disk = kept_gb * price["disk"]["usd_per_gb_month"]
    return {"machines": computers / month * 1000, "disk": disk / month * 1000, "month": month}


def read_speed(folder: Path) -> dict[str, Any]:
    """Read the result of the load test."""
    found: dict[str, Any] = json.loads((folder / "speed.json").read_text())
    return found
