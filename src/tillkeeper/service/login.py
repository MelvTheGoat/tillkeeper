"""Who is calling: an agent with a key, or a person who logged in.

An agent's key can check, report and read. Only a person can change a limit, answer a hold, stop
something or make a key. The two are different types here, so mixing them up fails the type check.
"""

import asyncio
import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime

from tillkeeper.contracts import ErrorCode, TillkeeperError
from tillkeeper.service.config import LOGIN_LIFE
from tillkeeper.service.db import Connection

AGENT_PREFIX = "tka"
PERSON_PREFIX = "tkh"
LONGEST_PASSWORD = 256
# Cost settings for scrypt, a slow hash that makes guessing passwords expensive.
_N, _R, _P = 2**15, 8, 1


@dataclass(frozen=True)
class AgentCaller:
    """An agent that sent a valid key."""

    key_id: str
    owner: str
    agent: str
    place: str | None = None
    """A fingerprint of the network that the request came from."""


@dataclass(frozen=True)
class PersonCaller:
    """A person who logged in."""

    session_id: str
    owner: str
    name: str


def _new_secret(prefix: str) -> tuple[str, str, bytes]:
    """Make an ID, the full key to hand out once, and the hash to keep."""
    public, secret = secrets.token_hex(8), secrets.token_urlsafe(32)
    return public, f"{prefix}_{public}_{secret}", hashlib.sha256(secret.encode()).digest()


def _split(key: str, prefix: str) -> tuple[str, bytes]:
    parts = key.split("_", 2)
    if len(parts) != 3 or parts[0] != prefix:
        raise TillkeeperError(ErrorCode.NOT_LOGGED_IN)
    return parts[1], hashlib.sha256(parts[2].encode()).digest()


def hash_password(password: str) -> str:
    """Hash a password with a fresh random salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=2**26)
    return f"{base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def password_matches(password: str, saved: str) -> bool:
    """Check a password in constant time."""
    salt, digest = (base64.b64decode(part) for part in saved.split("$"))
    found = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=2**26)
    return hmac.compare_digest(found, digest)


# Checked when the name is unknown, so that a wrong name takes as long as a wrong password.
_NOBODY = hash_password(secrets.token_hex(16))


async def log_in(connection: Connection, owner: str, name: str, password: str) -> str:
    """Start a session for a person and return its key."""
    saved = await connection.fetchval(
        "SELECT password_hash FROM people WHERE owner = $1 AND name = $2", owner, name
    )
    # This is slow on purpose. In a thread, it does not hold up payments that want a check.
    fits = await asyncio.to_thread(password_matches, password, saved or _NOBODY)
    if not fits or saved is None:
        raise TillkeeperError(ErrorCode.NOT_LOGGED_IN)
    await connection.execute("DELETE FROM sessions WHERE expires_at < clock_timestamp()")
    session_id, key, secret_hash = _new_secret(PERSON_PREFIX)
    await connection.execute(
        "INSERT INTO sessions VALUES ($1, $2, $3, $4, clock_timestamp() + $5)",
        session_id,
        secret_hash,
        owner,
        name,
        LOGIN_LIFE,
    )
    return key


async def log_out(connection: Connection, person: PersonCaller) -> None:
    """End a session."""
    await connection.execute("DELETE FROM sessions WHERE session_id = $1", person.session_id)


async def read_person(connection: Connection, key: str) -> PersonCaller:
    """Find out which person this session key belongs to."""
    session_id, secret_hash = _split(key, PERSON_PREFIX)
    row = await connection.fetchrow(
        "SELECT secret_hash, owner, name FROM sessions"
        " WHERE session_id = $1 AND expires_at > clock_timestamp()",
        session_id,
    )
    if row is None or not hmac.compare_digest(row["secret_hash"], secret_hash):
        raise TillkeeperError(ErrorCode.NOT_LOGGED_IN)
    return PersonCaller(session_id, row["owner"], row["name"])


async def read_agent(connection: Connection, key: str) -> AgentCaller:
    """Find out which agent this key belongs to."""
    key_id, secret_hash = _split(key, AGENT_PREFIX)
    row = await connection.fetchrow(
        "SELECT secret_hash, owner, agent FROM agent_keys WHERE key_id = $1 AND revoked_at IS NULL",
        key_id,
    )
    if row is None or not hmac.compare_digest(row["secret_hash"], secret_hash):
        raise TillkeeperError(ErrorCode.NOT_LOGGED_IN)
    return AgentCaller(key_id, row["owner"], row["agent"])


async def make_agent_key(
    connection: Connection, person: PersonCaller, agent: str
) -> tuple[str, str]:
    """Make a key for an agent. Returns its ID and the key, which is shown only once."""
    key_id, key, secret_hash = _new_secret(AGENT_PREFIX)
    await connection.execute(
        "INSERT INTO agent_keys (key_id, secret_hash, owner, agent, created_by)"
        " VALUES ($1, $2, $3, $4, $5)",
        key_id,
        secret_hash,
        person.owner,
        agent,
        person.name,
    )
    return key_id, key


async def revoke_agent_key(
    connection: Connection, person: PersonCaller, key_id: str, now: datetime
) -> str:
    """Turn a key off for good. Returns the agent it belonged to."""
    agent: str | None = await connection.fetchval(
        "UPDATE agent_keys SET revoked_at = coalesce(revoked_at, $3)"
        " WHERE key_id = $1 AND owner = $2 RETURNING agent",
        key_id,
        person.owner,
        now,
    )
    if agent is None:
        raise TillkeeperError(ErrorCode.NOT_FOUND)
    return agent
