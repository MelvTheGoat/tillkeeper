"""Read the simulator's settings, and fill in the ones that come from real payments."""

import itertools
import json
import math
import random
import tomllib
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

SOURCES = ("payments", "acb", "assumption")


@dataclass(frozen=True)
class Constant:
    """One number, or a few that belong together, and where it comes from."""

    name: str
    value: Any
    source: str
    why: str


class Settings:
    """All constants, by name: `settings["prices.lowest_usdc"]`."""

    def __init__(self, constants: dict[str, Constant]) -> None:
        self.constants = constants

    def __getitem__(self, name: str) -> Any:
        return self.constants[name].value


def _look_up(results: Any, path: str) -> Any:
    for key in path.split("."):
        results = results[key]
    return results


def read_settings(payments: Path) -> Settings:
    """Read every constant. `payments` is the file with our totals of real payments."""
    results = json.loads(payments.read_text())
    text = files("tillkeeper_research.sim").joinpath("settings.toml").read_text()
    constants = {}
    for group, items in tomllib.loads(text).items():
        for name, item in items.items():
            value = item["value"]
            if item["source"] == "payments":
                value = _look_up(results, value)
            full = f"{group}.{name}"
            constants[full] = Constant(full, value, item["source"], item["why"])
    return Settings(constants)


def between(rng: random.Random, ends: list[float]) -> float:
    """Pick a number between two ends, spread evenly on a log scale."""
    low, high = ends
    return math.exp(rng.uniform(math.log(low), math.log(high)))


def from_spread(spread: dict[str, float], at: float) -> float:
    """Read a value out of a published spread. `at` is between 0 and 1.

    Between two known points it follows a straight line on a log scale. Beyond the first and last
    point it uses the first and last value, because we know nothing about the ends.
    """
    points = sorted((int(name[1:]) / 100, value) for name, value in spread.items())
    if at <= points[0][0]:
        return points[0][1]
    for (left, low), (right, high) in itertools.pairwise(points):
        if at <= right:
            part = (at - left) / (right - left)
            # Adding one keeps zeros usable on a log scale.
            return math.exp(math.log1p(low) * (1 - part) + math.log1p(high) * part) - 1
    return points[-1][1]


def pick(rng: random.Random, shares: dict[str, float]) -> str:
    """Pick a name, more often if its share is larger."""
    return rng.choices(list(shares), weights=list(shares.values()))[0]
