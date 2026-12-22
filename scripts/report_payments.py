"""Turn the collected payments into totals: results/payments.json and the tables in docs/data.md.

Run scripts/collect_payments.py first. The results hold totals and spreads only, no wallet.
"""

import json
from pathlib import Path
from typing import Any

import polars as pl
from tillkeeper_research import clean, history
from tillkeeper_research.chain import CHAINS
from tillkeeper_research.report import write_pages

ROOT = Path(__file__).parent.parent
FOLDER = ROOT / "data/payments"
OTHER_CHOICES = (0.5, 0.75, 0.9, 0.95)


def at_listed_price(payments: pl.DataFrame, offers: pl.DataFrame) -> dict[str, Any]:
    """Say how often a payment is exactly a price that the seller lists."""
    prices = offers.group_by("payee").agg(prices=pl.col("listed_units").unique())
    exact = payments.join(prices, on="payee").with_columns(
        exact=pl.col("units").is_in(pl.col("prices"))
    )
    each = exact.group_by("payee").agg(pl.col("exact").mean())
    return {
        "share_of_payments": round(float(str(exact["exact"].mean())), 4),
        "sellers": len(each),
        "sellers_with_nine_in_ten": each.filter(pl.col("exact") >= 0.9).height,
    }


def describe(payments: pl.DataFrame, offers: pl.DataFrame) -> dict[str, Any]:
    """Describe the payments that are left after cleaning."""
    payees = history.by_payee(payments)
    days = history.per_payer_and_day(payments)
    counts = payments.group_by("payee").len()["len"]
    by_hour = payments.group_by(hour=pl.col("time") // 3600 % 24).len().sort("hour")["len"]
    return {
        "at_listed_price": at_listed_price(payments, offers),
        "ten_largest_sellers_share_of_payments": round(
            int(counts.top_k(clean.FEWEST_SHOWN).sum()) / len(payments), 4
        ),
        "per_seller": {
            name: history.spread(payees[name])
            for name in (
                "payments",
                "payers",
                "repeat_payers",
                "days_seen",
                "prices",
                "main_price_share",
                "median_usdc",
            )
        },
        "per_payment": {"usdc": history.spread(payments["units"] / clean.UNITS_PER_USDC)},
        "per_payer_and_day": {
            name: history.spread(days[name]) for name in ("payments", "payees", "usdc")
        },
        "seconds_between_same_pair": history.spread(history.gaps(payments)),
        "payments_by_hour_utc": [round(n / len(payments), 4) for n in by_hour.to_list()],
    }


def report(name: str, offers: pl.DataFrame) -> dict[str, Any]:
    """Clean and describe one network."""
    files = sorted((FOLDER / name).glob("*.parquet"))
    payments = pl.read_parquet(files)
    offers = offers.filter(pl.col("chain") == name)
    steps = list(clean.steps(payments, offers["payee"]))
    before_last, last = steps[-2].payments, steps[-1].payments
    by_day = last.group_by(pl.col("time") // 86400).agg(
        payments=pl.len(), usdc=pl.col("units").sum() / clean.UNITS_PER_USDC
    )
    found: dict[str, Any] = {
        "first_day": files[0].stem,
        "last_day": files[-1].stem,
        "days": len(files),
        "steps": [{"step": s.name} | clean.shown(clean.totals(s.payments)) for s in steps],
        "other_choices_for_fed_sellers": [
            {"share": share} | clean.shown(clean.totals(clean.not_fed(before_last, share)))
            for share in OTHER_CHOICES
        ],
    }
    everyone = history.by_payee(next(s.payments for s in steps if s.name == clean.NO_SELF))
    found["every_listed_seller"] = {
        name: history.spread(everyone[name])
        for name in ("payers", "new_payers_per_day", "repeat_payers")
    }
    if last["payee"].n_unique() >= clean.FEWEST_SHOWN:
        found["payments_per_day"] = history.spread(by_day["payments"])
        found["usdc_per_day"] = history.spread(by_day["usdc"])
        found["after_cleaning"] = describe(last, offers)
    return found


def main() -> None:
    offers = pl.read_parquet(FOLDER / "sellers.parquet")
    results = {name: report(name, offers) for name in CHAINS}
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results/payments.json").write_text(json.dumps(results, indent=2) + "\n")
    write_pages(ROOT)
    for name, found in results.items():
        print(name, found["first_day"], "to", found["last_day"])
        for step in found["steps"]:
            print("  ", step)


if __name__ == "__main__":
    main()
