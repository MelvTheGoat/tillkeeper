"""What each payee's history looks like, as spreads over all payees and never one by one."""

import polars as pl

from tillkeeper_research.clean import FEWEST_SHOWN, UNITS_PER_USDC

POINTS = (0.05, 0.25, 0.5, 0.75, 0.95)

type Spread = dict[str, float]


def spread(values: pl.Series) -> Spread | None:
    """Return five points of a spread, from low to high, or nothing if there is too little data."""
    values = values.drop_nulls()
    if len(values) < FEWEST_SHOWN:
        return None
    found = {f"p{round(p * 100)}": values.quantile(p, "linear") for p in POINTS}
    return {name: float(f"{value:.6g}") for name, value in found.items() if value is not None}


def by_payee(payments: pl.DataFrame) -> pl.DataFrame:
    """One row per payee: age, payers, repeat payers and how steady its prices are."""
    pairs = payments.group_by("payee", "payer").agg(times=pl.len())
    repeat = pairs.group_by("payee").agg(repeat_payers=(pl.col("times") > 1).mean())
    ordered = payments.sort("time")
    return (
        ordered.group_by("payee")
        .agg(
            payments=pl.len(),
            payers=pl.col("payer").n_unique(),
            days_seen=(pl.col("time") // 86400).n_unique(),
            age_days=(pl.col("time").max() - pl.col("time").min()) / 86400,
            prices=pl.col("units").n_unique(),
            main_price_share=pl.col("units").unique_counts().max() / pl.len(),
            median_usdc=pl.col("units").median() / UNITS_PER_USDC,
        )
        .join(repeat, on="payee")
        # A seller that was seen for less than a day counts as one day.
        .with_columns(new_payers_per_day=pl.col("payers") / pl.col("age_days").clip(lower_bound=1))
    )


def gaps(payments: pl.DataFrame) -> pl.Series:
    """Return the seconds between two payments from the same payer to the same payee."""
    ordered = payments.sort("time")
    return ordered.select(pl.col("time").diff().over("payer", "payee")).to_series().drop_nulls()


def per_payer_and_day(payments: pl.DataFrame) -> pl.DataFrame:
    """One row per payer and day: how many payments, how many payees and how much money."""
    return payments.group_by("payer", day=pl.col("time") // 86400).agg(
        payments=pl.len(),
        payees=pl.col("payee").n_unique(),
        usdc=pl.col("units").sum() / UNITS_PER_USDC,
    )
