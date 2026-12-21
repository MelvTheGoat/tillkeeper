"""Shared help for scripts that talk to the service started by `make up`."""

import secrets
import subprocess
from typing import Any

import httpx

CORE = "http://127.0.0.1:8400"
SIGNER = "http://127.0.0.1:8401"
USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
PAYEE = "0x" + "ab" * 20
type Headers = dict[str, str]


def new_owner(policy: str) -> tuple[str, Headers]:
    """Create a new owner with one person and return that person's login."""
    owner, password = f"try-{secrets.token_hex(4)}", secrets.token_hex(12)
    command = ["docker", "compose", "exec", "-T", "api", "python", "-m", "tillkeeper.service"]
    subprocess.run(  # noqa: S603 - every word is ours
        [*command, "create-owner", owner, "ada", "-"],
        input=f"{password}\n{policy}",
        text=True,
        check=True,
    )
    login = {"owner": owner, "name": "ada", "password": password}
    reply = httpx.post(f"{CORE}/v1/login", json=login).raise_for_status()
    return owner, {"Authorization": f"Bearer {reply.json()['session_key']}"}


def new_key(person: Headers, agent: str) -> Headers:
    """Make a key for an agent."""
    reply = httpx.post(f"{CORE}/v1/keys", json={"agent": agent}, headers=person)
    return {"Authorization": f"Bearer {reply.raise_for_status().json()['key']}"}


def payment(owner: str, agent: str, units: int, **changes: Any) -> dict[str, Any]:
    """Build a payment request."""
    return {
        "owner": owner,
        "agent": agent,
        "network": "eip155:84532",
        "asset": USDC,
        "payee": PAYEE,
        "amount": str(units),
        "resource": "https://seller.example/report",
        "retry_key": secrets.token_hex(8),
    } | changes


def to_sign(request: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """Build what the signer needs to know about a payment."""
    names = ("network", "asset", "payee", "amount", "resource")
    return {name: request[name] for name in names} | {"max_timeout_seconds": 60} | changes
