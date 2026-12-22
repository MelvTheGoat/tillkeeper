"""Turn public payments into the facts that the live service uses about payees.

A buyer costs nothing to fake, so each buyer is weighed by the money it spent at *other* sellers
that are hard to fake: the ones with the most buyers. We call these the anchors.
"""

from collections.abc import Collection

import polars as pl

from tillkeeper.risk.trust import CAREFUL_MONEY
from tillkeeper_research.clean import UNITS_PER_USDC, not_fed, with_buyers

ANCHORS = 50
"""How many sellers are anchors. With more, the smallest one gets easier to fake."""


def find_anchors(payments: pl.DataFrame, count: int = ANCHORS) -> list[str]:
    """Pick the sellers with the most buyers, and then the ones with the most careful buyers.

    The second step throws out a seller whose many buyers never bought anywhere else.
    """
    clean = not_fed(with_buyers(payments))
    buyers = clean.group_by("payee").agg(buyers=pl.col("payer").n_unique())
    first = _top(buyers, "buyers", 2 * count)
    weighed = careful_buyers(clean, first)
    return _top(weighed.filter(pl.col("careful_buyers") > 0), "careful_buyers", count)


def _top(sellers: pl.DataFrame, by: str, count: int) -> list[str]:
    ordered = sellers.sort([by, "payee"], descending=[True, False])
    return ordered["payee"].head(count).to_list()


def careful_buyers(payments: pl.DataFrame, anchors: Collection[str]) -> pl.DataFrame:
    """Count each seller's buyers by the money they spent at anchors, without this seller."""
    pairs = payments.group_by("payee", "payer").agg(
        usdc=pl.col("units").sum() / UNITS_PER_USDC, times=pl.len()
    )
    at_anchor = pl.when(pl.col("payee").is_in(list(anchors))).then("usdc").otherwise(0.0)
    elsewhere = at_anchor.sum().over("payer") - at_anchor
    came_back = pl.when(pl.col("times") > 1).then(1.0).otherwise(0.5)
    weight = (elsewhere / CAREFUL_MONEY).clip(0, 1) * came_back
    # Weigh the buyers first: inside a group, the sum over a buyer would see only one seller.
    weighed = pairs.with_columns(weight=weight)
    return weighed.group_by("payee").agg(careful_buyers=pl.col("weight").sum().round(6))


def payee_facts(payments: pl.DataFrame, anchors: Collection[str]) -> pl.DataFrame:
    """One row for each payee, in the form that `load-payees` reads. Leave out self-payments first.

    The facts mean the same as in the simulator, because the risk model learned them there.
    """
    until = pl.lit(payments["time"].max())
    pairs = payments.group_by("payee", "payer").agg(times=pl.len())
    repeat = pairs.group_by("payee").agg(came_back_share=(pl.col("times") > 1).mean())
    days = ((pl.col("time").max() - pl.col("time").min()) / 86400).clip(lower_bound=1)
    return (
        payments.group_by("payee")
        .agg(
            first_seen=pl.col("time").min(),
            buyers=pl.col("payer").n_unique(),
            buyers_per_day=pl.col("payer").n_unique() / days,
            same_price_share=pl.col("units").unique_counts().max() / pl.len(),
        )
        .join(repeat, on="payee")
        .join(careful_buyers(payments, anchors), on="payee")
        .with_columns(pl.from_epoch(until).alias("until"), pl.from_epoch("first_seen"))
        .with_columns(pl.col("until", "first_seen").dt.replace_time_zone("UTC"))
        .sort("payee")
    )
