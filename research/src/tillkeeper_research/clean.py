"""Take the payments that tell us nothing about real buying out of the data.

Every step has a reason, and the report shows the numbers after each one.
"""

from collections.abc import Iterator
from dataclasses import dataclass

import polars as pl

FEWEST_BUYERS = 10
TOP_TWO_SHARE = 0.9
"""A seller is "fed" if its two largest payers bring at least this share of its money. This number
is our own choice. The report shows what other choices give."""

UNITS_PER_USDC = 1_000_000
NO_SELF = "No payments to oneself"
FEWEST_SHOWN = 10
"""Totals and spreads over fewer wallets than this could point at one of them. We hide them."""


@dataclass(frozen=True)
class Step:
    """The data after one step."""

    name: str
    payments: pl.DataFrame


def with_buyers(payments: pl.DataFrame, fewest: int = FEWEST_BUYERS) -> pl.DataFrame:
    """Keep sellers that at least this many different wallets have paid."""
    return payments.filter(pl.col("payer").n_unique().over("payee") >= fewest)


def top_two_share(payments: pl.DataFrame) -> pl.DataFrame:
    """For each seller, work out which share of its money comes from its two largest payers."""
    by_payer = payments.group_by("payee", "payer").agg(pl.col("units").sum())
    return by_payer.group_by("payee").agg(
        share=pl.col("units").top_k(2).sum() / pl.col("units").sum().clip(lower_bound=1)
    )


def not_fed(payments: pl.DataFrame, most: float = TOP_TWO_SHARE) -> pl.DataFrame:
    """Leave out sellers that get nearly all their money from one or two wallets."""
    fine = top_two_share(payments).filter(pl.col("share") < most)
    return payments.join(fine.select("payee"), on="payee", how="semi")


def steps(payments: pl.DataFrame, sellers: pl.Series) -> Iterator[Step]:
    """Clean the payments of one network, step by step."""
    yield Step("All signed USDC payments", payments)
    payments = payments.filter(pl.col("payee").is_in(sellers.unique().to_list()))
    yield Step("Paid to a listed x402 seller", payments)
    payments = payments.filter(pl.col("payer") != pl.col("payee"))
    yield Step(NO_SELF, payments)
    payments = with_buyers(payments)
    yield Step(f"Sellers with at least {FEWEST_BUYERS} buyers", payments)
    payments = not_fed(payments)
    yield Step("Sellers not fed by one or two payers", payments)


def shown(found: dict[str, float | int | None]) -> dict[str, float | int | None]:
    """Hide totals that cover too few sellers."""
    few = int(found["sellers"] or 0) < FEWEST_SHOWN
    return dict.fromkeys(found) if few else found


def totals(payments: pl.DataFrame) -> dict[str, float | int | None]:
    """Sum up a set of payments. Nothing here points at one wallet."""
    middle = payments["units"].median()
    return {
        "payments": len(payments),
        "usdc": round(int(payments["units"].sum()) / UNITS_PER_USDC, 2),
        "median_usdc": None if middle is None else float(str(middle)) / UNITS_PER_USDC,
        "payers": payments["payer"].n_unique(),
        "sellers": payments["payee"].n_unique(),
    }
