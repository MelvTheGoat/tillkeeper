"""Collect signed USDC payments on Base and Polygon, and the public lists of x402 sellers.

The files go to data/payments, which git ignores. There is one file per day and network. A day that
is already there is not read again. One day takes about a minute, and both networks run together.
"""

import argparse
import asyncio
import sys
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import polars as pl
from tillkeeper_research import sellers
from tillkeeper_research.chain import CHAINS, Chain, Node, find_block, read_payments

FOLDER = Path(__file__).parent.parent / "data/payments"
BLOCKS_PER_REQUEST = 1000
DAY = timedelta(days=1)


def start_of(day: date) -> int:
    """Return the first second of a day, in UTC."""
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())


async def collect(http: httpx.AsyncClient, chain: Chain, days: list[date]) -> None:
    """Read the missing days of one network."""
    node = Node(http, chain.node)
    folder = FOLDER / chain.name
    folder.mkdir(parents=True, exist_ok=True)
    newest = await node.newest_block()
    todo = [day for day in days if not (folder / f"{day}.parquet").exists()]
    edges = {day: start_of(day) for d in todo for day in (d, d + DAY)}
    found = await asyncio.gather(*(find_block(node, at, newest) for at in edges.values()))
    block = dict(zip(edges, found, strict=True))
    for day in todo:
        began = time.monotonic()
        starts = range(block[day], block[day + DAY], BLOCKS_PER_REQUEST)
        parts = await asyncio.gather(
            *(
                read_payments(
                    node,
                    chain.usdc,
                    first,
                    min(first + BLOCKS_PER_REQUEST, block[day + DAY]) - 1,
                )
                for first in starts
            )
        )
        payments = pl.concat([part for part, _ in parts]).sort("block")
        inside = pl.col("time").is_between(start_of(day), start_of(day + DAY), closed="left")
        if not payments.select(inside.all()).item():
            raise SystemExit(f"{chain.name} {day}: some payments are from another day")
        missing = sum(count for _, count in parts)
        temporary = folder / f"{day}.part"
        payments.write_parquet(temporary)
        temporary.rename(folder / f"{day}.parquet")
        print(
            f"{chain.name} {day}: {len(payments)} payments, {missing} signatures without a"
            f" transfer, {time.monotonic() - began:.0f} s",
            flush=True,
        )


async def collect_sellers(http: httpx.AsyncClient) -> None:
    """Read the lists of sellers as they are now."""
    lists = await asyncio.gather(*(sellers.read_list(http, source) for source in sellers.LISTS))
    for source, (offers, entries) in zip(sellers.LISTS, lists, strict=True):
        print(f"{source}: {entries} entries, {offers['payee'].n_unique()} payees on our networks")
    pl.concat([offers for offers, _ in lists]).write_parquet(FOLDER / "sellers.parquet")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--until", type=date.fromisoformat, help="the last day, in UTC")
    parser.add_argument("--chain", choices=CHAINS, action="append")
    args = parser.parse_args()
    last = args.until or datetime.now(UTC).date() - DAY
    if last >= datetime.now(UTC).date():
        sys.exit("The last day must be over.")
    days = [last - DAY * back for back in range(args.days)]
    async with httpx.AsyncClient(timeout=60) as http:
        FOLDER.mkdir(parents=True, exist_ok=True)
        await asyncio.gather(
            collect_sellers(http), *(collect(http, CHAINS[c], days) for c in args.chain or CHAINS)
        )


if __name__ == "__main__":
    asyncio.run(main())
