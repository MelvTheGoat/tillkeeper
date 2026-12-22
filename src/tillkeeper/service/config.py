"""Settings, read from environment variables."""

import base64
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tillkeeper.contracts import BASE_SEPOLIA

PUBLIC_NODE = "https://sepolia.base.org"
TOKEN_LIFE = timedelta(seconds=60)
TOKEN_LIFE_AFTER_APPROVAL = timedelta(minutes=5)
SIGNATURE_LIFE = timedelta(minutes=5)
"""The longest a signed payment can stay valid. The signer has the same limit."""
SETTLE_DELAY = timedelta(seconds=60)
"""Extra time after a signature expires, so that the blockchain has final answers."""
LOOK_AGAIN = timedelta(seconds=30)
"""How long a payment that cannot be settled yet waits for the next try."""
REPEAT_WINDOW = timedelta(minutes=10)
"""How long a payment that went through stops the same one, if the agent thinks it failed."""
LOGIN_LIFE = timedelta(hours=12)


@dataclass(frozen=True)
class Settings:
    """Everything the core service needs to start."""

    database_url: str
    redis_url: str
    token_key: Ed25519PrivateKey
    signer_url: str | None = None
    signer_secret: str | None = None
    nodes: Mapping[str, str] = field(default_factory=dict)
    """A blockchain node for each network."""
    webhook_key: bytes | None = None
    """The secrets of all webhooks are worked out from this one."""
    private_webhooks: bool = False
    """Webhooks may go to addresses inside our own network, and over plain HTTP."""
    checks_per_second: int = 50
    """How many requests one key may make each second."""
    metrics_port: int | None = None
    """Where to serve the numbers for Prometheus."""
    usd_per_hour: float | None = None
    """What all machines of this installation cost in an hour, for the dashboard."""


def read_key(path: Path) -> Ed25519PrivateKey:
    """Read a key file: 32 random bytes in base64."""
    return Ed25519PrivateKey.from_private_bytes(base64.b64decode(path.read_text().strip()))


def _read_secret(path: str | None) -> bytes | None:
    if not path:
        return None
    secret = base64.b64decode(Path(path).read_text().strip(), validate=True)
    if len(secret) < 32:
        raise SystemExit("TILLKEEPER_WEBHOOK_KEY_FILE: it must hold at least 32 bytes")
    return secret


def read_settings(env: Mapping[str, str] = os.environ) -> Settings:
    """Read the settings. A missing one stops the service with a clear message."""
    needed = ["TILLKEEPER_DATABASE_URL", "TILLKEEPER_REDIS_URL", "TILLKEEPER_TOKEN_KEY_FILE"]
    missing = [name for name in needed if not env.get(name)]
    if missing:
        raise SystemExit(f"Set these environment variables: {', '.join(missing)}")
    nodes = {BASE_SEPOLIA: env.get("TILLKEEPER_BASE_SEPOLIA_NODE", PUBLIC_NODE)}
    if local := env.get("TILLKEEPER_LOCAL_CHAIN_NODE"):
        nodes["eip155:31337"] = local
    return Settings(
        database_url=env["TILLKEEPER_DATABASE_URL"],
        redis_url=env["TILLKEEPER_REDIS_URL"],
        token_key=read_key(Path(env["TILLKEEPER_TOKEN_KEY_FILE"])),
        signer_url=env.get("TILLKEEPER_SIGNER_URL"),
        signer_secret=env.get("TILLKEEPER_SIGNER_SECRET"),
        nodes=nodes,
        webhook_key=_read_secret(env.get("TILLKEEPER_WEBHOOK_KEY_FILE")),
        private_webhooks=env.get("TILLKEEPER_PRIVATE_WEBHOOKS", "") == "yes",
        checks_per_second=int(env.get("TILLKEEPER_CHECKS_PER_SECOND", "50")),
        metrics_port=int(port) if (port := env.get("TILLKEEPER_METRICS_PORT")) else None,
        usd_per_hour=float(price) if (price := env.get("TILLKEEPER_USD_PER_HOUR")) else None,
    )
