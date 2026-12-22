"""Check the collected payments in two ways, on random samples, in about a minute.

1. Does another company's node report the same payments?
2. Who sent the payments to the chain? Facilitators publish the addresses they send from. A payment
   that one of them sent is an x402 payment. Not every facilitator publishes its addresses, so the
   share is a lower limit.
"""

import asyncio
import json
import random
from collections.abc import Collection
from pathlib import Path

import httpx
import polars as pl
from tillkeeper_research import sellers
from tillkeeper_research.chain import CHAINS, Chain, Node, read_payments
from tillkeeper_research.numbers import share

ROOT = Path(__file__).parent.parent
RANGES = 25
BLOCKS = 100
"""The most that the second node allows in one request."""
SAMPLE = 400
SEED = 7


async def same_on_second_node(http: httpx.AsyncClient, chain: Chain, days: pl.DataFrame) -> int:
    """Compare random ranges of blocks. Stop at the first difference."""
    node = Node(http, chain.second_node, at_once=1)
    first, last = int(str(days["block"].min())), int(str(days["block"].max()))
    pick = random.Random(SEED)  # noqa: S311 - a sample, not a secret
    seen = 0
    for _ in range(RANGES):
        start = pick.randrange(first, last - BLOCKS)
        found, _ = await read_payments(node, chain.usdc, start, start + BLOCKS - 1)
        ours = days.filter(pl.col("block").is_between(start, start + BLOCKS - 1))
        if sorted(found.rows()) != sorted(ours.rows()):
            raise SystemExit(f"{chain.name}: the nodes differ in blocks {start} to {start + 99}")
        seen += len(found)
    return seen


async def sent_by_facilitators(
    http: httpx.AsyncClient, chain: Chain, payments: pl.DataFrame, signers: Collection[str]
) -> dict[str, float | int]:
    """Look up who sent a random sample of payments."""
    node = Node(http, chain.node)
    sample = payments.sample(min(SAMPLE, len(payments)), seed=SEED)["transaction"]
    found = await asyncio.gather(*(node.ask("eth_getTransactionByHash", tx) for tx in sample))
    return share(sum(str(tx["from"]).lower() in signers for tx in found), len(found))


async def main() -> None:
    results = {}
    offers = pl.read_parquet(ROOT / "data/payments/sellers.parquet")
    async with httpx.AsyncClient(timeout=30) as http:
        lists = await asyncio.gather(
            *(sellers.read_signers(http, url) for url in sellers.FACILITATORS)
        )

        async def one(chain: Chain) -> None:
            days = pl.read_parquet(ROOT / f"data/payments/{chain.name}/*.parquet")
            signers = {address for signer in lists for address in signer[chain.name]}
            listed = pl.col("payee").is_in(
                offers.filter(pl.col("chain") == chain.name)["payee"].unique().to_list()
            )
            same, inside, outside = await asyncio.gather(
                same_on_second_node(http, chain, days),
                sent_by_facilitators(http, chain, days.filter(listed), signers),
                sent_by_facilitators(http, chain, days.filter(~listed), signers),
            )
            results[chain.name] = {
                "same_on_two_nodes": {"payments": same, "block_ranges": RANGES},
                "known_facilitator_addresses": len(signers),
                "sent_by_known_facilitator": {
                    "paid_to_listed_seller": inside,
                    "paid_to_someone_else": outside,
                },
            }

        await asyncio.gather(*(one(chain) for chain in CHAINS.values()))
    text = json.dumps(dict(sorted(results.items())), indent=2) + "\n"
    (ROOT / "results/payments_check.json").write_text(text)
    print(text)


if __name__ == "__main__":
    asyncio.run(main())
