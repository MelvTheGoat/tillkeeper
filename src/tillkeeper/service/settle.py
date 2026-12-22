"""Find out what became of money that was set aside.

Money is freed only when we know that the payment can never happen:

- the signer says the token was never used, and has cancelled it, or
- the signature has expired and the blockchain says it was never used.

If we cannot find out, the money stays set aside. If there is no signer to ask, we count it as
spent. So do card and bank payments, because our signer never sees them. An agent's word is never
enough.
"""

import asyncio
import logging
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

import asyncpg
import httpx

from tillkeeper.service import budget
from tillkeeper.service.allowance import FromAllowance
from tillkeeper.service.config import LOOK_AGAIN, SETTLE_DELAY, Settings, SignerAddress
from tillkeeper.service.db import Pool, log_event

log = logging.getLogger("tillkeeper")

AT_ONCE = 20
NOT_SIGNED_HERE = ("card", "bank")
"""Somebody else makes these payments. Our signer knows nothing about them."""
LOOK_NOW_LIMIT = 3
"""The most seconds that an agent waits for this when it reports a failed payment."""
# The first 4 bytes of the hash of "authorizationState(address,bytes32)", from EIP-3009.
_AUTHORIZATION_STATE = "0xe94a0102"
# The hash of "Transfer(address,address,uint256)", which marks each transfer of a token.
_TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
BLOCKS_AT_ONCE = 2_000
"""How many blocks we ask about in one question. Many nodes refuse to search more."""


@dataclass(frozen=True)
class Signed:
    """What the signer says about one token."""

    used: bool
    payer: str | None = None
    asset: str | None = None
    network: str | None = None
    nonce: str | None = None
    valid_before: int | None = None


class SignerRecords(Protocol):
    """Where to ask what was signed."""

    async def look_up(self, owner: str, token_id: str) -> Signed | None:
        """Say if a token was used. An unused one is cancelled. None if the owner has no signer."""


class Chain(Protocol):
    """Where to ask what was paid."""

    async def was_paid(self, signed: Signed) -> bool:
        """Say if a signed payment went through."""


class SignerClient:
    """Asks one signer service."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        address: SignerAddress,
        *,
        speaks_for: Callable[[str], bool] = lambda _: True,
    ) -> None:
        """Connect. `speaks_for` says for which owners we believe this signer."""
        self._http, self._url, self._secret = http, address.url.rstrip("/"), address.secret
        self._speaks_for = speaks_for

    async def look_up(self, owner: str, token_id: str) -> Signed:
        """Ask the signer about one token. It refuses if the wallet belongs to somebody else.

        Else a signer that has never seen the token would say "not used", and we would give back
        money that another signer has paid.
        """
        reply = await self._http.post(
            f"{self._url}/tokens/{token_id}",
            params={"owner": owner},
            headers={"Authorization": f"Bearer {self._secret}"},
        )
        reply.raise_for_status()
        return Signed(**reply.json())

    async def from_allowances(self, recorded: int) -> list[FromAllowance]:
        """Ask for payments that were signed while the signer could not reach us."""
        reply = await self._http.post(
            f"{self._url}/allowance-payments/{recorded}",
            headers={"Authorization": f"Bearer {self._secret}"},
        )
        reply.raise_for_status()
        found = [FromAllowance(**payment) for payment in reply.json()]
        if not all(self._speaks_for(payment.owner) for payment in found):
            raise ValueError("the signer tells of payments of somebody else's agents")
        return found


class Signers:
    """Knows which signer to ask about whose payments."""

    def __init__(self, http: httpx.AsyncClient, settings: Settings) -> None:
        owners_of: dict[SignerAddress, set[str]] = {}
        for owner, address in settings.signers.items():
            owners_of.setdefault(address, set()).add(owner)
        self._by_owner: dict[str, SignerClient] = {}
        self._all: list[SignerClient] = []
        for address, owners in owners_of.items():
            client = SignerClient(http, address, speaks_for=owners.__contains__)
            self._by_owner |= dict.fromkeys(owners, client)
            self._all.append(client)
        self._rest: SignerClient | None = None
        if settings.signer:
            self._rest = SignerClient(
                http, settings.signer, speaks_for=lambda owner: owner not in settings.signers
            )
            self._all.append(self._rest)

    def __iter__(self) -> Iterator[SignerClient]:
        """Go through all signers."""
        return iter(self._all)

    async def look_up(self, owner: str, token_id: str) -> Signed | None:
        """Ask the signer of this owner about a token."""
        signer = self._by_owner.get(owner, self._rest)
        return await signer.look_up(owner, token_id) if signer else None


class EvmChain:
    """Asks a blockchain node if a signed transfer was used."""

    def __init__(self, http: httpx.AsyncClient, nodes: Mapping[str, str]) -> None:
        self._http, self._nodes = http, nodes

    async def was_paid(self, signed: Signed) -> bool:
        """Read `authorizationState` from the token contract.

        A node can fall behind and miss a payment in a newer block. So "not paid" counts only if
        the node has seen a block from after the payment's last valid second. A node of another
        network has never seen the payment at all, so we ask for its chain ID first.
        """
        if not (signed.payer and signed.nonce and signed.network and signed.valid_before):
            raise ValueError("the signer's record is not complete")
        node = self._nodes[signed.network]
        if f"eip155:{int(await self._ask(node, 'eth_chainId'), 16)}" != signed.network:
            raise ValueError("the node belongs to another network")
        block = await self._ask(node, "eth_getBlockByNumber", "latest", False)
        call = _AUTHORIZATION_STATE + signed.payer[2:].lower().zfill(64) + signed.nonce[2:]
        question = {"to": signed.asset, "data": call}
        result = await self._ask(node, "eth_call", question, block["number"])
        if len(result) != 66:
            raise ValueError("the node gave an answer we cannot read")
        if int(result, 16) != 0:
            return True
        if int(block["timestamp"], 16) <= signed.valid_before:
            raise ValueError("the node is behind")
        return False

    async def find_transfers(
        self,
        *,
        network: str,
        asset: str,
        sender: str,
        receiver: str,
        least: int,
        since: datetime,
    ) -> list[str]:
        """Return an ID for each transfer of at least this much since then, oldest first."""
        node = self._nodes[network]
        last = int(await self._ask(node, "eth_blockNumber"), 16)
        first, step = last, BLOCKS_AT_ONCE
        while first > 0:
            block = await self._ask(node, "eth_getBlockByNumber", hex(first), False)
            if int(block["timestamp"], 16) <= since.timestamp():
                break
            first, step = max(0, first - step), step * 2
        topics = [_TRANSFER, *("0x" + a[2:].lower().zfill(64) for a in (sender, receiver))]
        found = []
        for start in range(first, last + 1, BLOCKS_AT_ONCE):
            end = min(last, start + BLOCKS_AT_ONCE - 1)
            area = {
                "address": asset,
                "topics": topics,
                "fromBlock": hex(start),
                "toBlock": hex(end),
            }
            for entry in await self._ask(node, "eth_getLogs", area):
                if int(entry["data"], 16) >= least and not entry.get("removed"):
                    found.append(f"{entry['transactionHash']}/{int(entry['logIndex'], 16)}")
        return found

    async def _ask(self, node: str, method: str, *params: object) -> Any:
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        reply = await self._http.post(node, json=body)
        reply.raise_for_status()
        return reply.json()["result"]


def make_settler(pool: Pool, http: httpx.AsyncClient, settings: Settings) -> "Settler":
    """Build a settler that asks the signer and the nodes from the settings."""
    return Settler(pool, Signers(http, settings), EvmChain(http, settings.nodes))


class Settler:
    """Works through money that was set aside, one payment at a time."""

    def __init__(self, pool: Pool, signer: SignerRecords | None, chain: Chain | None) -> None:
        self._pool, self._signer, self._chain = pool, signer, chain

    async def run_once(self, *, now: datetime | None = None) -> int:
        """Settle everything that can be settled now. Returns how many were.

        A payment that cannot be settled yet waits a while before the next try, so that it never
        holds up the others.
        """
        now = now or await self._pool.fetchval("SELECT clock_timestamp()")
        done = 0
        while rows := await self._pool.fetch(
            "UPDATE ledger SET next_look_at = $1::timestamptz + $2::interval"
            " WHERE decision_id IN (SELECT decision_id FROM ledger"
            "  WHERE state = 'held' AND token_expires_at < $1 AND next_look_at < $1"
            "  ORDER BY next_look_at LIMIT $3 FOR UPDATE SKIP LOCKED)"
            " RETURNING decision_id, owner, token_id, settle_by,"
            "  (SELECT request->>'network' FROM decisions d"
            "   WHERE d.decision_id = ledger.decision_id) AS network",
            now,
            LOOK_AGAIN,
            AT_ONCE,
        ):
            done += sum(await asyncio.gather(*(self._try(row, now) for row in rows)))
        return done

    async def look_now(self, decision_id: str) -> None:
        """An agent says that a payment failed. See if the money left anyway.

        If we cannot find out quickly, the money stays set aside and `run_once` asks again.
        """
        if self._signer is None or self._chain is None:
            return
        row = await self._pool.fetchrow(
            "SELECT decision_id, l.owner, token_id, clock_timestamp() AS now"
            " FROM ledger l JOIN decisions USING (decision_id)"
            " WHERE decision_id = $1 AND state = 'held' AND request->>'network' <> ALL ($2)",
            decision_id,
            NOT_SIGNED_HERE,
        )
        if row is None:
            return
        try:
            async with asyncio.timeout(LOOK_NOW_LIMIT):
                signed = await self._signer.look_up(row["owner"], row["token_id"])
                if signed is None:
                    return
                if not signed.used:
                    await self._finish(row, "released", "never_signed", row["now"])
                elif await self._chain.was_paid(signed):  # It fails if it is too early to say no.
                    await self._finish(row, "spent", "paid", row["now"])
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError) as error:
            log.info("no answer yet about %s: %s", decision_id, type(error).__name__)

    async def _try(self, row: asyncpg.Record, now: datetime) -> bool:
        try:
            return await self._settle(row, now)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            # Keep the money set aside and try again later.
            log.warning("could not settle %s: %s", row["decision_id"], type(error).__name__)
            return False

    async def _settle(self, row: asyncpg.Record, now: datetime) -> bool:
        signed = None
        if self._signer and row["network"] not in NOT_SIGNED_HERE:
            signed = await self._signer.look_up(row["owner"], row["token_id"])
        if signed is None:
            return now > row["settle_by"] and await self._finish(row, "spent", "no_signer", now)
        if not signed.used:
            return await self._finish(row, "released", "never_signed", now)
        if signed.valid_before is None or now.timestamp() < (
            signed.valid_before + SETTLE_DELAY.total_seconds()
        ):
            return False
        if self._chain is None:
            return await self._finish(row, "spent", "no_chain", now)
        if await self._chain.was_paid(signed):
            return await self._finish(row, "spent", "paid", now)
        return await self._finish(row, "released", "signature_expired", now)

    async def _finish(self, row: asyncpg.Record, state: str, why: str, now: datetime) -> bool:
        async with self._pool.acquire() as connection, connection.transaction():
            await budget.lock_owner(connection, row["owner"])
            change = budget.mark_spent if state == "spent" else budget.release
            if not await change(connection, row["decision_id"]):
                return False
            await log_event(
                connection,
                at=now,
                owner=row["owner"],
                kind=f"money_{state}",
                actor="settler",
                decision_id=row["decision_id"],
                data={"why": why},
            )
        return True
