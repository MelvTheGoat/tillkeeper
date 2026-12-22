"""Compare the simulator with real payments, and describe what a run holds."""

from typing import Any

import polars as pl

from tillkeeper_research import history
from tillkeeper_research.giveaways import single_field_scores
from tillkeeper_research.sim.attacks import ATTACKS
from tillkeeper_research.sim.honest import HARD_CASES
from tillkeeper_research.sim.world import USDC

HONEST_SAMPLE = 40_000
PER_ATTACK = 400


def as_real(payments: pl.DataFrame) -> pl.DataFrame:
    """Write honest, settled payments the way the real ones are stored."""
    return payments.filter((pl.col("attack") == "") & pl.col("settled")).select(
        time=pl.col("at").cast(pl.Int64), payer="agent", payee="payee", units="units"
    )


def spreads(payments: pl.DataFrame) -> dict[str, Any]:
    """Describe a run with the same numbers that describe the real payments."""
    real = as_real(payments)
    payees, days = history.by_payee(real), history.per_payer_and_day(real)
    hours = real.group_by(hour=pl.col("time") // 3600 % 24).len().sort("hour")["len"]
    return {
        "per_seller": {
            name: history.spread(payees[name])
            for name in ("median_usdc", "prices", "main_price_share")
        },
        "per_payer_and_day": {
            name: history.spread(days[name]) for name in ("payments", "payees", "usdc")
        },
        "seconds_between_same_pair": history.spread(history.gaps(real)),
        "payments_by_hour_utc": [round(n / len(real), 4) for n in hours.to_list()],
    }


def attack_table(payments: pl.DataFrame) -> list[dict[str, Any]]:
    """Count the attacks of each kind, with the money that was really lost."""
    lost = (pl.col("units") - pl.col("fair_units")).filter(pl.col("settled")).sum() / USDC
    found = payments.group_by("attack").agg(
        attacks=pl.col("attack_id").n_unique(), payments=pl.len(), lost_usdc=lost.round(2)
    )
    rows = {row["attack"]: row for row in found.to_dicts()}
    return [rows[name] | {"what": what} for name, what in ATTACKS.items() if name in rows]


def case_table(payments: pl.DataFrame) -> list[dict[str, Any]]:
    """Count the honest payments that look unusual."""
    honest = payments.filter(pl.col("attack") == "")
    found = honest.group_by("case").agg(payments=pl.len(), agents=pl.col("agent").n_unique())
    rows = {row["case"]: row for row in found.to_dicts()}
    return [rows[name] | {"what": what} for name, what in HARD_CASES.items() if name in rows]


def giveaway_table(payments: pl.DataFrame) -> dict[str, tuple[str, float]]:
    """Find the most telling single field, for all attacks together and for each kind."""
    honest = payments.filter(pl.col("attack") == "").sample(HONEST_SAMPLE, seed=1)
    kinds = {name: payments.filter(pl.col("attack") == name) for name in ATTACKS}
    # Every kind counts the same, or the kinds with many payments would hide the others.
    even = pl.concat(
        [k.sample(PER_ATTACK, with_replacement=True, seed=1) for k in kinds.values() if len(k)]
    )
    found = {}
    for name, attack in {"all": even, **kinds}.items():
        field, score = next(iter(single_field_scores(attack, honest).items()))
        found[name] = (field, round(score, 3))
    return found
