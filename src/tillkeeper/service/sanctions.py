"""Keep the wallet addresses on the US sanctions list up to date.

The list comes from OFAC, the office of the US Treasury that runs it. It is one large XML file,
about 130 MB in December 2026. It is read piece by piece, so it never fills the memory.
"""

import asyncio
import logging
import tempfile
from collections.abc import Set
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import IO
from xml.etree import ElementTree

import httpx

from tillkeeper.service.db import Connection, Pool
from tillkeeper.service.metrics import ran

log = logging.getLogger("tillkeeper")

LIST_URL = (
    "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/SDN_ADVANCED.XML"
)
BETWEEN_CHECKS = timedelta(hours=6)
BETWEEN_TRIES = timedelta(minutes=15)
"""How long to wait after a failed try."""
LARGEST_FILE = 1_000_000_000
SMALLEST_SHARE = 0.5
"""A new list with fewer than half of the old addresses is probably broken. It is not used."""


class BadListError(Exception):
    """The new list looks wrong, so the old one stays."""


@dataclass(frozen=True)
class SanctionsList:
    """The part of the list that we need."""

    published: date
    addresses: Set[str]


def same_form(address: str) -> str:
    """Write an address the way payment requests do. Case has no meaning after "0x"."""
    return address.lower() if address[:2].lower() == "0x" else address


def read_list(file: IO[bytes] | Path) -> SanctionsList:
    """Take the date and every wallet address, of any currency, out of the file."""
    published: date | None = None
    kinds: set[str | None] = set()
    addresses: set[str] = set()
    # The file has no document type, and the parser refuses files that grow without end.
    for _, item in ElementTree.iterparse(file):  # noqa: S314 - from the US Treasury over HTTPS
        tag = item.tag.rpartition("}")[2]
        if tag == "DateOfIssue" and published is None:
            year, month, day = (int(part.text or 0) for part in item)
            published = date(year, month, day)
        elif tag == "FeatureType" and (item.text or "").startswith("Digital Currency Address"):
            kinds.add(item.get("ID"))
        elif tag == "Feature" and item.get("FeatureTypeID") in kinds:
            details = (x.text for x in item.iter() if x.tag.endswith("}VersionDetail"))
            addresses |= {same_form(text.strip()) for text in details if text and text.strip()}
        elif tag in {"DistinctParty", "Location", "IDRegDocument", "SanctionsEntry"}:
            item.clear()
    if published is None or not addresses:
        raise BadListError("The file has no date or no wallet addresses")
    return SanctionsList(published, addresses)


async def save(pool: Pool, new: SanctionsList, version: str) -> None:
    """Replace the old addresses with the new ones, all at once."""
    async with pool.acquire() as connection, connection.transaction():
        before = await connection.fetchval("SELECT count(*) FROM sanctioned")
        if len(new.addresses) < before * SMALLEST_SHARE:
            raise BadListError(f"The new list has {len(new.addresses)} addresses, not {before}")
        await connection.execute("DELETE FROM sanctioned WHERE address != ALL($1)", new.addresses)
        await connection.execute(
            "INSERT INTO sanctioned SELECT unnest($1::text[]) ON CONFLICT DO NOTHING",
            new.addresses,
        )
        await connection.execute(
            "INSERT INTO sanctions_list (published, version, checked_at)"
            " VALUES ($1, $2, clock_timestamp()) ON CONFLICT (only_row) DO UPDATE"
            " SET published = $1, version = $2, checked_at = clock_timestamp()",
            new.published,
            version,
        )


async def refresh(pool: Pool, http: httpx.AsyncClient) -> bool:
    """Load the list if it has changed. Returns whether a new one was loaded."""
    async with http.stream("GET", LIST_URL, follow_redirects=True, timeout=60) as reply:
        reply.raise_for_status()
        version = reply.headers.get("last-modified", "")
        known = await pool.fetchval(
            "UPDATE sanctions_list SET checked_at = clock_timestamp()"
            " WHERE version = $1 AND version != '' RETURNING true",
            version,
        )
        if known:
            return False
        with tempfile.TemporaryFile() as file:
            async for chunk in reply.aiter_bytes():
                if file.tell() + len(chunk) > LARGEST_FILE:
                    raise BadListError("The file is far too large")
                file.write(chunk)
            file.seek(0)
            new = await asyncio.to_thread(read_list, file)
    await save(pool, new, version)
    log.info("loaded %d sanctioned addresses, list of %s", len(new.addresses), new.published)
    return True


async def keep_fresh(pool: Pool) -> None:
    """Look for a new list again and again. If that fails, the old one stays in use."""
    async with httpx.AsyncClient() as http:
        while True:
            wait = BETWEEN_CHECKS
            try:
                await refresh(pool, http)
                ran("sanctions")
            except Exception:
                wait = BETWEEN_TRIES
                log.exception("could not refresh the sanctions list, the loaded one stays in use")
            await asyncio.sleep(wait.total_seconds())


async def too_old(connection: Connection, within: timedelta | None) -> bool:
    """Say if the list is missing, or if nobody has looked for a newer one for this long.

    Without a time, any list will do, and none as well. That is for test money only.
    """
    if within is None:
        return False
    fresh = await connection.fetchval(
        "SELECT checked_at > clock_timestamp() - $1::interval FROM sanctions_list", within
    )
    return not fresh


async def loaded_list(pool: Pool) -> date | None:
    """Return the date of the list in use, or nothing if none was ever loaded."""
    found: date | None = await pool.fetchval("SELECT published FROM sanctions_list")
    return found
