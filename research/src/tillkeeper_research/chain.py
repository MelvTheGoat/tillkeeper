"""Read signed USDC payments from public blockchain nodes.

A signed payment is one that the payer signs and somebody else sends to the chain. x402 pays this
way. The USDC contract writes two lines for each: "authorization used", with the payer, and
directly after it "transfer", with the payer, the payee and the amount.
"""

import asyncio
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import httpx
import polars as pl

AUTHORIZATION_USED = "0x98de503528ee59b575ef0c0a2576a82497bfc029a5685b209e9ec333479b10a5"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
PAYERS_PER_REQUEST = 100
TRIES = 6

COLUMNS = {
    "block": pl.Int64,
    "time": pl.Int64,
    "transaction": pl.String,
    "payer": pl.String,
    "payee": pl.String,
    "units": pl.Int64,
}

type Log = dict[str, Any]


@dataclass(frozen=True)
class Chain:
    """A network, its USDC contract and a public node that needs no key."""

    name: str
    network: str
    usdc: str
    node: str
    second_node: str
    """Another company's node, to check the first."""


CHAINS = {
    chain.name: chain
    for chain in (
        Chain(
            "base",
            "eip155:8453",
            "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913",
            "https://base-rpc.publicnode.com",
            "https://base.drpc.org",
        ),
        Chain(
            "polygon",
            "eip155:137",
            "0x3c499c542cef5e3811e1192ce70d8cc03d5c3359",
            "https://polygon-bor-rpc.publicnode.com",
            "https://polygon.drpc.org",
        ),
    )
}


class NodeError(Exception):
    """The node did not give a usable answer."""


class Node:
    """Asks one public node, a few questions at a time, and waits when it says to slow down."""

    def __init__(self, http: httpx.AsyncClient, url: str, *, at_once: int = 6) -> None:
        self._http = http
        self._url = url
        self._slots = asyncio.Semaphore(at_once)

    async def ask(self, method: str, *params: Any) -> Any:
        """Ask one question. Try again after a short wait if the node is busy."""
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        problem = ""
        for attempt in range(TRIES):
            async with self._slots:
                try:
                    reply = await self._http.post(self._url, json=body)
                    data = reply.json()
                except (httpx.HTTPError, ValueError) as error:
                    data = {"error": type(error).__name__}
            if isinstance(data, dict) and data.get("result") is not None:
                return data["result"]
            problem = str(data.get("error") if isinstance(data, dict) else data)[:200]
            await asyncio.sleep(0.5 * 2**attempt)
        raise NodeError(f"{method}: {problem}")

    async def newest_block(self) -> int:
        """Return the number of the newest block."""
        return int(await self.ask("eth_blockNumber"), 16)

    async def time_of(self, block: int) -> int:
        """Return when a block was made, in seconds since 1970."""
        found = await self.ask("eth_getBlockByNumber", hex(block), False)
        return int(found["timestamp"], 16)

    async def logs(self, contract: str, topics: Sequence[Any], first: int, last: int) -> list[Log]:
        """Return the lines that a contract wrote between two blocks, both included."""
        where = {
            "address": contract,
            "topics": topics,
            "fromBlock": hex(first),
            "toBlock": hex(last),
        }
        found: list[Log] = await self.ask("eth_getLogs", where)
        return found


def wallet(topic: str) -> str:
    """Take the wallet address out of a log field, which is padded with zeros."""
    return "0x" + topic[-40:].lower()


def join_logs(used: Iterable[Log], transfers: Iterable[Log]) -> tuple[pl.DataFrame, int]:
    """Match each used signature to the transfer right after it.

    Returns the payments, and how many signatures had no transfer. A signature can also be used to
    receive a payment, and both kinds write the same lines.
    """
    after = {(t["transactionHash"], int(t["logIndex"], 16)): t for t in transfers}
    rows, missing = [], 0
    for line in used:
        transfer = after.get((line["transactionHash"], int(line["logIndex"], 16) + 1))
        if transfer is None or wallet(transfer["topics"][1]) != wallet(line["topics"][1]):
            missing += 1
            continue
        rows.append(
            {
                "block": int(line["blockNumber"], 16),
                "time": int(line["blockTimestamp"], 16),
                "transaction": line["transactionHash"],
                "payer": wallet(transfer["topics"][1]),
                "payee": wallet(transfer["topics"][2]),
                "units": int(transfer["data"], 16),
            }
        )
    return pl.DataFrame(rows, schema=COLUMNS), missing


async def read_payments(
    node: Node, contract: str, first: int, last: int
) -> tuple[pl.DataFrame, int]:
    """Read every signed payment between two blocks, both included."""
    used = await node.logs(contract, [AUTHORIZATION_USED], first, last)
    payers = sorted({line["topics"][1] for line in used})
    groups = [payers[i : i + PAYERS_PER_REQUEST] for i in range(0, len(payers), PAYERS_PER_REQUEST)]
    parts = await asyncio.gather(
        *(node.logs(contract, [TRANSFER, group], first, last) for group in groups)
    )
    return join_logs(used, (line for part in parts for line in part))


async def find_block(node: Node, time: int, newest: int) -> int:
    """Find the first block made at or after a time.

    Networks change how fast they make blocks, so this measures the speed instead of assuming one.
    It stays close to the answer, because some nodes keep only recent blocks.
    """
    now, before = await node.time_of(newest), await node.time_of(max(0, newest - 10_000))
    speed = max(1, min(newest, 10_000)) / max(1, now - before)
    guess = min(newest, max(0, newest - round((now - time) * speed)))
    step = 1000
    low = high = guess
    while low > 0 and await node.time_of(low) >= time:
        low, high, step = max(0, low - step), low, step * 2
    step = 1000
    while high < newest and await node.time_of(high) < time:
        low, high, step = high, min(newest, high + step), step * 2
    while low < high:
        middle = (low + high) // 2
        if await node.time_of(middle) < time:
            low = middle + 1
        else:
            high = middle
    return low
