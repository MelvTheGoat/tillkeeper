"""Read public lists of x402 sellers, and the addresses that facilitators send payments from.

Only the payment address and the listed prices are kept. A seller's web address could say who owns
a wallet, and we do not need to know that.
"""

import asyncio
from collections.abc import Iterable, Mapping
from typing import Any

import httpx
import polars as pl

from tillkeeper_research.chain import CHAINS

LISTS = {
    "coinbase": "https://api.cdp.coinbase.com/platform/v2/x402/discovery/resources",
    "payai": "https://facilitator.payai.network/discovery/resources",
}
FACILITATORS = (
    "https://facilitator.payai.network/supported",
    "https://x402.polygon.technology/supported",
    "https://facilitator.openx402.ai/supported",
    "https://facilitator.daydreams.systems/supported",
    "https://x402.dexter.cash/supported",
    "https://facilitator.ultravioletadao.xyz/supported",
)
PAGE = 1000
TRIES = 5
COLUMNS = {"chain": pl.String, "payee": pl.String, "listed_units": pl.Int64, "source": pl.String}

_OLD_NAMES = {"base": "base", "polygon": "polygon"}
_CHAIN_OF = {chain.network: name for name, chain in CHAINS.items()} | _OLD_NAMES


async def _get(http: httpx.AsyncClient, url: str, **params: int) -> dict[str, Any]:
    problem: Exception | None = None
    for attempt in range(TRIES):
        try:
            reply = await http.get(url, params=params)
            reply.raise_for_status()
            data: dict[str, Any] = reply.json()
        except (httpx.HTTPError, ValueError) as error:
            problem = error
            await asyncio.sleep(0.5 * 2**attempt)
        else:
            return data
    raise RuntimeError(f"{url} did not answer") from problem


def read_offers(items: Iterable[Mapping[str, Any]], source: str) -> pl.DataFrame:
    """Keep the offers that ask for USDC on a network we study."""
    rows = []
    for item in items:
        for offer in item.get("accepts") or ():
            chain = _CHAIN_OF.get(str(offer.get("network")))
            if chain is None or str(offer.get("asset")).lower() != CHAINS[chain].usdc:
                continue
            units = str(offer.get("amount") or offer.get("maxAmountRequired") or "")
            rows.append(
                {
                    "chain": chain,
                    "payee": str(offer.get("payTo")).lower(),
                    "listed_units": int(units) if units.isdecimal() and len(units) < 19 else None,
                    "source": source,
                }
            )
    return pl.DataFrame(rows, schema=COLUMNS)


async def read_list(http: httpx.AsyncClient, source: str) -> tuple[pl.DataFrame, int]:
    """Read one whole list. Returns the offers and how many entries the list has."""
    first = await _get(http, LISTS[source], limit=PAGE, offset=0)
    total = int(first["pagination"]["total"])
    slots = asyncio.Semaphore(4)

    async def page(offset: int) -> dict[str, Any]:
        async with slots:
            return await _get(http, LISTS[source], limit=PAGE, offset=offset)

    pages = [first, *await asyncio.gather(*(page(at) for at in range(PAGE, total, PAGE)))]
    items = [item for each in pages for item in each["items"]]
    if len(items) < total * 0.99:
        raise RuntimeError(f"{source} gave {len(items)} of {total} entries")
    return read_offers(items, source), total


async def read_signers(http: httpx.AsyncClient, url: str) -> dict[str, set[str]]:
    """Return the addresses that one facilitator says it sends payments from, per network."""
    signers = (await _get(http, url)).get("signers", {})
    return {
        name: {
            address.lower()
            for key in ("eip155:*", chain.network)
            for address in signers.get(key, ())
        }
        for name, chain in CHAINS.items()
    }
