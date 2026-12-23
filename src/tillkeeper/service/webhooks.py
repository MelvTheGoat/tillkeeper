"""Tell the owner's own systems that something needs a person.

The format is Standard Webhooks 1.0.0, so any library for it can check our signatures:
https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md

A message is written in the same database step as the change that it tells about. So none gets lost,
and none tells of something that did not happen. The worker sends it, and tries again if needed.
"""

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import random
import secrets
import socket
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Annotated, Any
from urllib.parse import urlsplit

import asyncpg
import httpx
from pydantic import Field

from tillkeeper.contracts import ErrorCode, TillkeeperError
from tillkeeper.contracts.types import NO_NUL, Contract, Name, Time
from tillkeeper.service.db import Connection, Pool, log_event
from tillkeeper.service.login import PersonCaller
from tillkeeper.service.metrics import ran

log = logging.getLogger("tillkeeper")

MOST_WEBHOOKS = 10
AT_ONCE = 20
TIMEOUT = 15
"""Seconds. The format asks for 15 to 30."""
PAUSE = 1
"""Seconds between two looks for new messages."""
WAITS = tuple(
    timedelta(seconds=s) for s in (5, 300, 1800, 7200, 18_000, 36_000, 50_400, 72_000, 86_400)
)
"""How long to wait after each failed try. This is the example in the format."""
KEEP = timedelta(days=7)
"""Finished messages are deleted after this time."""


class WebhookBody(Contract):
    """Where to send the messages."""

    url: Annotated[str, Field(min_length=1, max_length=2048, pattern=NO_NUL)]


class Webhook(Contract):
    """An address that gets our messages."""

    webhook_id: Name
    url: str
    created_at: Time
    last_problem: str | None = None
    """Why the last try failed. Empty if it worked."""


class NewWebhook(Webhook):
    """A new address, with the secret that proves that a message is from us."""

    secret: str
    """Give this to the library that checks the signatures."""


def secret_of(key: bytes, webhook_id: str) -> bytes:
    """Work out the secret of one webhook. We never store it."""
    return hmac.new(key, webhook_id.encode(), hashlib.sha256).digest()


def sign(secret: bytes, message_id: str, at: int, body: str) -> dict[str, str]:
    """Return the headers that prove where a message came from."""
    signed = hmac.new(secret, f"{message_id}.{at}.{body}".encode(), hashlib.sha256).digest()
    return {
        "webhook-id": message_id,
        "webhook-timestamp": str(at),
        "webhook-signature": f"v1,{base64.b64encode(signed).decode()}",
    }


async def announce(
    connection: Connection, owner: str, kind: str, data: Mapping[str, Any], now: datetime
) -> None:
    """Write a message to all of the owner's webhooks. Call it in the step that it tells about."""
    body = {"type": kind, "timestamp": now.isoformat(), "data": data}
    await connection.execute(
        "INSERT INTO webhook_messages (message_id, webhook_id, body, at, next_try_at)"
        " SELECT $1, webhook_id, $2, $3, $3 FROM webhooks WHERE owner = $4 AND removed_at IS NULL",
        f"msg_{secrets.token_hex(12)}",
        json.dumps(body, separators=(",", ":")),
        now,
        owner,
    )


type _Address = ipaddress.IPv4Address | ipaddress.IPv6Address
_HOLDS_IPV4 = tuple(map(ipaddress.IPv6Network, ("::/96", "64:ff9b::/96")))
"""IPv6 addresses that end in an IPv4 address. A network may pass them on to that address."""


def _is_public(address: _Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address) and any(address in n for n in _HOLDS_IPV4):
        address = ipaddress.IPv4Address(address.packed[-4:])
    return address.is_global and not address.is_multicast


class NotSent(Exception):
    """A message did not arrive. The text is safe to show to the owner."""


async def find_address(host: str, port: int) -> str:
    """Look up a host, and refuse addresses inside our own network.

    Otherwise an owner could make our worker talk to machines that only we can reach. We connect to
    the address that we checked, so a second answer from the name server changes nothing.
    """
    try:
        loop = asyncio.get_running_loop()
        found = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise NotSent("the name of this host is not known") from error
    addresses = [ipaddress.ip_address(info[4][0]) for info in found]
    if not addresses or not all(map(_is_public, addresses)):
        raise NotSent("this address is not on the public internet")
    return str(addresses[0])


class Webhooks:
    """Keeps the list of webhooks and sends the messages."""

    def __init__(self, pool: Pool, key: bytes | None, *, private: bool = False) -> None:
        """Set up. With `private`, addresses inside our own network and plain HTTP are fine."""
        self._pool, self._key, self._private = pool, key, private

    # What a person can do.

    async def add(self, person: PersonCaller, url: str) -> NewWebhook:
        """Add an address, and send it a first message."""
        if self._key is None:
            raise TillkeeperError(
                ErrorCode.UNAVAILABLE, "Set TILLKEEPER_WEBHOOK_KEY_FILE to use webhooks."
            )
        self._check(url)
        webhook_id = f"hook_{secrets.token_hex(12)}"
        async with self._pool.acquire() as connection, connection.transaction():
            now: datetime = await connection.fetchval("SELECT clock_timestamp()")
            added = await connection.execute(
                "INSERT INTO webhooks (webhook_id, owner, url, created_by, created_at)"
                " SELECT $1, $2, $3, $4, $5 WHERE (SELECT count(*) FROM webhooks"
                "  WHERE owner = $2 AND removed_at IS NULL) < $6",
                webhook_id,
                person.owner,
                url,
                person.name,
                now,
                MOST_WEBHOOKS,
            )
            if added != "INSERT 0 1":
                raise TillkeeperError(
                    ErrorCode.INVALID_REQUEST, f"url: you can have {MOST_WEBHOOKS} webhooks"
                )
            await self._log(connection, person, "webhook_added", webhook_id, now)
            await announce(
                connection, person.owner, "webhook.added", {"webhook_id": webhook_id}, now
            )
        secret = base64.b64encode(secret_of(self._key, webhook_id)).decode()
        return NewWebhook(webhook_id=webhook_id, url=url, created_at=now, secret=f"whsec_{secret}")

    def _check(self, url: str) -> None:
        try:
            parts = urlsplit(url)
            fine = bool(parts.hostname) and (parts.port or 443) > 0
        except ValueError:
            fine = False
        if not fine or parts.username is not None or parts.password is not None:
            raise TillkeeperError(ErrorCode.INVALID_REQUEST, "url: this is not a web address")
        if parts.scheme != "https" and not (self._private and parts.scheme == "http"):
            raise TillkeeperError(ErrorCode.INVALID_REQUEST, "url: it must start with https://")

    async def remove(self, person: PersonCaller, webhook_id: str) -> None:
        """Stop sending messages to an address."""
        async with self._pool.acquire() as connection, connection.transaction():
            now: datetime = await connection.fetchval("SELECT clock_timestamp()")
            done = await connection.execute(
                "UPDATE webhooks SET removed_at = $3"
                " WHERE webhook_id = $1 AND owner = $2 AND removed_at IS NULL",
                webhook_id,
                person.owner,
                now,
            )
            if done != "UPDATE 1":
                raise TillkeeperError(ErrorCode.NOT_FOUND)
            await self._log(connection, person, "webhook_removed", webhook_id, now)

    async def list(self, person: PersonCaller) -> list[Webhook]:
        """List the addresses in use."""
        rows = await self._pool.fetch(
            "SELECT webhook_id, url, created_at, last_problem FROM webhooks"
            " WHERE owner = $1 AND removed_at IS NULL ORDER BY created_at",
            person.owner,
        )
        return [Webhook.model_validate(dict(row)) for row in rows]

    @staticmethod
    async def _log(
        connection: Connection, person: PersonCaller, kind: str, webhook_id: str, now: datetime
    ) -> None:
        await log_event(
            connection,
            at=now,
            owner=person.owner,
            kind=kind,
            actor=f"person:{person.name}",
            data={"webhook_id": webhook_id},
        )

    # What the worker does.

    async def keep_sending(self) -> None:
        """Send new messages, again and again."""
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as http:
            while True:
                try:
                    while await self.send_due(http):
                        pass
                    await self.forget_old()
                    ran("webhooks")
                except Exception:
                    log.exception("could not send webhooks, trying again soon")
                await asyncio.sleep(PAUSE)

    async def forget_old(self) -> int:
        """Delete messages that were finished a while ago."""
        done = await self._pool.execute(
            "DELETE FROM webhook_messages WHERE next_try_at IS NULL"
            " AND at < clock_timestamp() - $1::interval",
            KEEP,
        )
        return int(done.split()[-1])

    async def send_due(self, http: httpx.AsyncClient) -> int:
        """Send the messages that are due. Returns how many we tried.

        A message is moved forward in time before we send it. So if we stop in the middle, it is
        sent again. A receiver can get a message twice, and `webhook-id` tells it so.
        """
        rows = await self._pool.fetch(
            "UPDATE webhook_messages m SET tries = tries + 1,"
            " next_try_at = clock_timestamp() + $1::interval FROM webhooks w"
            " WHERE w.webhook_id = m.webhook_id AND (m.message_id, m.webhook_id) IN ("
            "  SELECT message_id, webhook_id FROM webhook_messages"
            "  WHERE next_try_at <= clock_timestamp()"
            "  ORDER BY next_try_at LIMIT $2 FOR UPDATE SKIP LOCKED)"
            " RETURNING m.message_id, m.webhook_id, m.body, m.tries, w.url, w.removed_at",
            timedelta(seconds=TIMEOUT * 4),
            AT_ONCE,
        )
        await asyncio.gather(*(self._send(http, row) for row in rows))
        return len(rows)

    async def _send(self, http: httpx.AsyncClient, row: asyncpg.Record) -> None:
        if row["removed_at"] is not None:
            await self._finish(row, None)
            return
        wait: timedelta | None = None
        try:
            async with asyncio.timeout(TIMEOUT):
                reply = await self._post(http, row)
            if reply.is_success:
                await self._finish(row, None, delivered=True)
                return
            problem = f"it answered with status {reply.status_code}"
            if reply.status_code == httpx.codes.GONE:  # The receiver does not want them any more.
                await self._pool.execute(
                    "UPDATE webhooks SET removed_at = clock_timestamp(), last_problem = $2"
                    " WHERE webhook_id = $1",
                    row["webhook_id"],
                    problem,
                )
            asked = reply.headers.get("retry-after", "")
            wait = timedelta(seconds=min(int(asked), 86_400)) if asked.isdecimal() else None
        except NotSent as error:
            problem = str(error)
        except (httpx.HTTPError, TimeoutError) as error:
            problem = f"it did not answer: {type(error).__name__}"
        await self._finish(row, problem, wait=wait)

    async def _post(self, http: httpx.AsyncClient, row: asyncpg.Record) -> httpx.Response:
        if self._key is None:
            raise NotSent("the worker has no key for webhooks")
        url = httpx.URL(row["url"])
        now: datetime = await self._pool.fetchval("SELECT clock_timestamp()")
        secret = secret_of(self._key, row["webhook_id"])
        headers = sign(secret, row["message_id"], int(now.timestamp()), row["body"])
        headers |= {"content-type": "application/json", "user-agent": "tillkeeper"}
        extensions = {}
        if not self._private:
            address = await find_address(url.host, url.port or 443)
            headers["host"] = url.netloc.decode("ascii")
            extensions["sni_hostname"] = url.host  # The certificate must still be for the name.
            url = url.copy_with(host=address)
        request = http.build_request(
            "POST", url, content=row["body"], headers=headers, extensions=extensions
        )
        reply = await http.send(request, stream=True)
        await reply.aclose()  # We need only the status. The body could be endless.
        return reply

    async def _finish(
        self,
        row: asyncpg.Record,
        problem: str | None,
        *,
        delivered: bool = False,
        wait: timedelta | None = None,
    ) -> None:
        """Write down how it went, and when to try again."""
        again = None
        if problem is not None and row["tries"] <= len(WAITS):
            usual = WAITS[row["tries"] - 1] * random.uniform(1, 1.1)  # noqa: S311 - not a secret
            again = max(usual, wait or timedelta(0))
        async with self._pool.acquire() as connection, connection.transaction():
            await connection.execute(
                "UPDATE webhook_messages SET next_try_at = clock_timestamp() + $3::interval,"
                " delivered_at = CASE WHEN $4 THEN clock_timestamp() END"
                " WHERE message_id = $1 AND webhook_id = $2",
                row["message_id"],
                row["webhook_id"],
                again,
                delivered,
            )
            await connection.execute(
                "UPDATE webhooks SET last_problem = $2"
                " WHERE webhook_id = $1 AND removed_at IS NULL",
                row["webhook_id"],
                problem,
            )
