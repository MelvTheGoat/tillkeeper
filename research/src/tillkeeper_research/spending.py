"""How good are the spending forecasts and the budget warnings? Compared with simple rules."""

import random
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import accumulate, pairwise
from statistics import fmean, median
from typing import Any

import polars as pl

from tillkeeper.risk.forecast import DAY, ENOUGH_DAYS, MONTH, make_forecast
from tillkeeper_research.numbers import share

WEEK = 7 * DAY
LOOK_BACK = 90 * DAY
"""The live service looks back this far."""

type Hours = list[float]
type Simple = Callable[[Hours, int], float]

SIMPLE_RULES: dict[str, Simple] = {
    "same_as_last_time": lambda past, ahead: sum(past[-ahead:]),
    "average_of_7_days": lambda past, ahead: fmean(past[-WEEK:]) * ahead,
    "average_of_all_days": lambda past, ahead: fmean(past) * ahead,
}


def hourly(payments: pl.DataFrame, *, at: str = "at", who: str = "agent") -> dict[str, Hours]:
    """Return what each agent spent in every hour, from its first payment to the last hour."""
    rows = payments.with_columns(hour=(pl.col(at) // 3600).cast(pl.Int64))
    last = int(rows["hour"].max())  # type: ignore[arg-type]
    totals = rows.group_by(who, "hour").agg(usdc=pl.col("units").sum() / 1e6).sort(who, "hour")
    found: dict[str, Hours] = {}
    for (name,), part in totals.group_by([who], maintain_order=True):
        first = part["hour"][0]
        hours = [0.0] * (last - first + 1)
        for hour, usdc in zip(part["hour"], part["usdc"], strict=True):
            hours[hour - first] = usdc
        found[str(name)] = hours
    return found


@dataclass
class Errors:
    """Collects how far off the forecasts were, as a share of the usual spending."""

    off: dict[str, list[float]] = field(default_factory=dict)
    inside: int = 0
    below: int = 0
    above: int = 0

    def add(self, guesses: Mapping[str, float], real: float, usual: float) -> None:
        """Note how far each guess was from the real value."""
        for name, guess in guesses.items():
            self.off.setdefault(name, []).append(abs(real - guess) / usual)

    def show(self) -> dict[str, Any]:
        """Return the averages."""
        count = self.inside + self.below + self.above
        return {
            "forecasts": count,
            "error": {name: round(fmean(values), 3) for name, values in self.off.items()},
            "middle_error": {name: round(median(values), 3) for name, values in self.off.items()},
            "inside_range": share(self.inside, count),
            "below_range": share(self.below, count),
            "above_range": share(self.above, count),
        }

    def __add__(self, other: "Errors") -> "Errors":
        """Put two collections together."""
        names = [*self.off, *(name for name in other.off if name not in self.off)]
        off = {name: self.off.get(name, []) + other.off.get(name, []) for name in names}
        return Errors(
            off,
            self.inside + other.inside,
            self.below + other.below,
            self.above + other.above,
        )


def try_forecasts(
    agents: Mapping[str, Hours], ahead: Sequence[int], *, seed: int, fewest_days: int, tries: int
) -> dict[int, Errors]:
    """Forecast each agent at some random moments, and compare with what then happened."""
    found = {hours: Errors() for hours in ahead}
    for name, spent in agents.items():
        rng = random.Random(f"{seed}/{name}")  # noqa: S311 - picks moments, not a secret
        earliest, latest = fewest_days * DAY, len(spent) - max(ahead)
        if latest <= earliest:
            continue
        for _ in range(tries):
            now = rng.randint(earliest, latest)
            past = spent[max(0, now - LOOK_BACK) : now]
            forecast = make_forecast(past, seed=f"{name}/{now}")
            if forecast is None or not any(past):
                continue
            for hours in ahead:
                real = sum(spent[now : now + hours])
                view = forecast.spending(hours)
                guesses = {"ours": view.middle}
                guesses |= {rule: guess(past, hours) for rule, guess in SIMPLE_RULES.items()}
                errors = found[hours]
                errors.add(guesses, real, fmean(past) * hours)
                errors.inside += view.low <= real <= view.high
                errors.below += real < view.low
                errors.above += real > view.high
    return found


def try_new_agents(
    agents: Mapping[str, Hours], owner: Mapping[str, str], days: int
) -> dict[str, Errors]:
    """Forecast 30 days for agents that are only some days old, with and without borrowing.

    The other agents of the owner must have started at least two weeks earlier.
    """
    family: dict[str, list[str]] = {}
    for name in agents:
        family.setdefault(owner[name], []).append(name)
    found = {"alone": Errors(), "borrowed": Errors()}
    for name, spent in agents.items():
        now = days * DAY + 5
        left = len(spent) - now
        if left < MONTH:
            continue
        others = [agents[o][:-left] for o in family[owner[name]] if o != name]
        others = [o[-LOOK_BACK:] for o in others if len(o) >= now + ENOUGH_DAYS * DAY]
        if not others:
            continue
        real, usual = sum(spent[now : now + MONTH]), fmean(spent) * MONTH
        for how, lent in (("alone", []), ("borrowed", others)):
            forecast = make_forecast(spent[:now], lent, seed=name)
            if forecast is None:
                raise ValueError("an agent with a whole day always has a forecast")
            view, errors = forecast.spending(MONTH), found[how]
            errors.add({"ours": view.middle}, real, usual)
            errors.inside += view.low <= real <= view.high
            errors.below += real < view.low
            errors.above += real > view.high
    return found


START_DAY, WALK_DAYS, STEP = 7, 30, 6
"""We follow each budget from day 7 for 30 days, and ask for a forecast every six hours."""
GUESSED = {DAY: (1.0, 4.0), MONTH: (0.3, 1.2)}
"""How large a budget is, compared with what the agent needs on average. A day can cost far more
than the average day, so budgets for one day are larger."""
USED = 0.8
"""The usual simple rule: warn when this share of the budget is used."""


@dataclass
class Warned:
    """How early the warnings came, and how many of them were right."""

    budgets: int = 0
    ran_out: int = 0
    early: list[float] = field(default_factory=list)
    """Hours between the first warning of the last day and the end of the budget."""
    warnings: int = 0
    right: int = 0

    def show(self) -> dict[str, Any]:
        """Return the shares."""
        return {
            "budgets": self.budgets,
            "ran_out": self.ran_out,
            "warned_before": share(len(self.early), self.ran_out),
            "middle_hours_before": median(self.early) if self.early else None,
            "warnings": self.warnings,
            "right": share(self.right, self.warnings),
        }

    def __add__(self, other: "Warned") -> "Warned":
        """Put two results together."""
        return Warned(
            self.budgets + other.budgets,
            self.ran_out + other.ran_out,
            self.early + other.early,
            self.warnings + other.warnings,
            self.right + other.right,
        )


@dataclass
class Dates:
    """How far the likely dates were off, by how far away the real end was."""

    chance: list[tuple[float, bool]] = field(default_factory=list)
    """The chance that we gave for the next 24 hours, and whether it happened."""
    off_days: list[float] = field(default_factory=list)

    def __add__(self, other: "Dates") -> "Dates":
        """Put two results together."""
        return Dates(self.chance + other.chance, self.off_days + other.off_days)

    def show(self) -> dict[str, Any]:
        """Return how often a budget ran out, for each level of the chance that we gave."""
        edges = (0.0, 0.05, 0.25, 0.5, 0.75, 1.0)
        groups = []
        for low, high in pairwise(edges):
            part = [(c, h) for c, h in self.chance if low <= c < high or (high == 1.0 and c == 1.0)]
            if part:
                happened = share(sum(h for _, h in part), len(part))
                said = round(fmean(c for c, _ in part), 3)
                groups.append({"from": low, "to": high, "said": said, "happened": happened})
        return {
            "chances": groups,
            "likely_date": {
                "forecasts": len(self.off_days),
                "middle_days_off": round(median(self.off_days), 1) if self.off_days else None,
            },
        }


def follow_budgets(
    agents: Mapping[str, Hours], window: int, chances: Sequence[float], *, seed: int
) -> tuple[dict[str, Warned], Dates]:
    """Follow budgets until they run out, and note when each rule warns.

    The owner guessed how much the agent needs. Some budgets are too small and some are not. Most
    agents are watched from their second week on, when a budget for 30 days still fills up.
    """
    found = {f"{chance:.0%} chance": Warned() for chance in chances} | {"80% used": Warned()}
    dates = Dates()
    for name, spent in agents.items():
        rng = random.Random(f"{seed}/{name}/{window}")  # noqa: S311 - picks moments
        if len(spent) < (START_DAY + WALK_DAYS + 1) * DAY:
            continue
        start, used = START_DAY * DAY, _used(spent, window)
        limit = fmean(spent) * window * rng.uniform(*GUESSED[window])
        if used[start] > limit:
            continue
        hours = range(start, start + WALK_DAYS * DAY)
        end = next((hour for hour in hours if used[hour + 1] > limit), None)
        moments = range(start, hours.stop if end is None else end + 1, STEP)
        ours: list[tuple[int, float]] = []
        simple = []
        for now in moments:
            if used[now] >= USED * limit:
                simple.append(now)
            view = make_forecast(spent[max(0, now - LOOK_BACK) : now], seed=f"{name}/{now}")
            if view is None:
                continue
            out = view.run_out(spent[max(0, now - window) : now], window, limit)
            dates.chance.append((out.day, end is not None and end < now + DAY))
            ours.append((now, out.day))
            if out.likely_after is not None and end is not None and end - now > 2 * DAY:
                dates.off_days.append(abs(out.likely_after - (end - now)) / DAY)
        for chance in chances:
            likely = [at for at, said in ours if said >= chance]
            _judge(found[f"{chance:.0%} chance"], likely, end)
        _judge(found["80% used"], simple, end)
    return found, dates


def _used(spent: Hours, window: int) -> list[float]:
    """Return what counts towards a budget at the start of each hour."""
    total = list(accumulate(spent, initial=0.0))
    return [now - total[max(0, at - window)] for at, now in enumerate(total)]


def _judge(found: Warned, moments: Sequence[int], end: int | None) -> None:
    """Count at most one warning in 24 hours. Right means: it ran out within a day."""
    found.budgets += 1
    warnings = list(_once_a_day(moments))
    found.warnings += len(warnings)
    if end is None:
        return
    right = [at for at in warnings if end < at + DAY]
    found.ran_out += 1
    found.right += len(right)
    if right:
        found.early.append(end + 1 - right[0])


def _once_a_day(moments: Sequence[int]) -> Iterator[int]:
    silent_until = 0
    for at in moments:
        if at >= silent_until:
            yield at
            silent_until = at + DAY
