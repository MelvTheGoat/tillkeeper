"""Turn the collected payments into data/payee_facts.jsonl, for the live service.

Run scripts/collect_payments.py first. The file stays on this machine. Load it into the service:

    python -m tillkeeper.service load-payees data/payee_facts.jsonl

Pass --anchors FILE to choose the sellers yourself that make a buyer count, one address per line.
"""

import argparse
from pathlib import Path

import polars as pl
from tillkeeper_research.payees import find_anchors, payee_facts

ROOT = Path(__file__).parent.parent
FOLDER = ROOT / "data/payments"
OUT = ROOT / "data/payee_facts.jsonl"
CHAIN = "base"


def read_payments() -> pl.DataFrame:
    """Read all payments to listed sellers, without payments to oneself."""
    offers = pl.read_parquet(FOLDER / "sellers.parquet").filter(pl.col("chain") == CHAIN)
    payments = pl.read_parquet(sorted((FOLDER / CHAIN).glob("*.parquet")))
    listed = payments.join(offers.select("payee").unique(), on="payee", how="semi")
    return listed.filter(pl.col("payer") != pl.col("payee"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--anchors", type=Path, help="a file with one address on each line")
    args = parser.parse_args()
    payments = read_payments()
    chosen: Path | None = args.anchors
    anchors = chosen.read_text().lower().split() if chosen else find_anchors(payments)
    facts = payee_facts(payments, anchors)
    facts.with_columns(
        pl.col("first_seen", "until").dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    ).write_ndjson(OUT)
    print(f"Wrote facts about {facts.height} payees to {OUT.relative_to(ROOT)}.")


if __name__ == "__main__":
    main()
