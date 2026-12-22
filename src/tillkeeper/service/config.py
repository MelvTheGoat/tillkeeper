"""Settings, read from environment variables."""

import base64
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import TypeAdapter, ValidationError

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
class Shop:
    """How strangers pay for a check. See `paid_checks`."""

    wallet: str
    """With its capital letters. They hold a checksum, and facilitators insist on them."""
    facilitator: str
    """The address of a service that checks signed payments and puts them on the blockchain."""
    price: Decimal = Decimal("0.001")
    """In USDC. An assumption: no other price has been tried."""


@dataclass(frozen=True)
class SignerAddress:
    """Where to find a signer, and the secret that opens it for us."""

    url: str
    secret: str


@dataclass(frozen=True)
class Settings:
    """Everything the core service needs to start."""

    database_url: str
    redis_url: str
    token_key: Ed25519PrivateKey
    signer: SignerAddress | None = None
    """The signer of every owner who is not in the next list."""
    signers: Mapping[str, SignerAddress] = field(default_factory=dict)
    """The signers of owners with a wallet of their own."""
    nodes: Mapping[str, str] = field(default_factory=dict)
    """A blockchain node for each network."""
    webhook_key: bytes | None = None
    """The secrets of all webhooks are worked out from this one."""
    private_webhooks: bool = False
    """Webhooks may go to addresses inside our own network, and over plain HTTP."""
    checks_per_second: int = 50
    """How many requests one key may make each second."""
    paid_checks: Shop | None = None
    """How strangers pay for a check. Without it, they cannot."""
    sanctions_within: timedelta | None = None
    """Pay nothing if nobody has looked for a newer sanctions list for this long."""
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


def _read_signers(path: str | None) -> Mapping[str, SignerAddress]:
    """Read a file with one entry for each owner who has a signer of their own."""
    if not path:
        return {}
    try:
        return TypeAdapter(dict[str, SignerAddress]).validate_json(Path(path).read_bytes())
    except ValidationError as error:
        # The file holds secrets, so the message must not show what is in it.
        where = ", ".join(".".join(map(str, e["loc"])) or "file" for e in error.errors())
        raise SystemExit(f"TILLKEEPER_SIGNERS_FILE: not in the right format: {where}") from None


def _read_shop(env: Mapping[str, str]) -> Shop | None:
    names = [f"TILLKEEPER_PAID_CHECKS_{name}" for name in ("WALLET", "FACILITATOR", "PRICE")]
    wallet, facilitator, price = (env.get(name) for name in names)
    if not wallet and not facilitator:
        return None
    if not facilitator or not wallet or not re.fullmatch("0x[0-9a-fA-F]{40}", wallet):
        raise SystemExit(f"Set {names[0]} to a wallet address and {names[1]} to a web address.")
    if wallet[2:] == wallet[2:].lower() and re.search("[a-f]", wallet[2:]):
        raise SystemExit(f"{names[0]}: write the address with its capital letters")
    shop = Shop(wallet, facilitator.rstrip("/"))
    if not price:
        return shop
    if not re.fullmatch(r"\d{1,6}(\.\d{1,6})?", price) or not Decimal(price):
        raise SystemExit(f"{names[2]}: write an amount of USDC, like 0.001")
    return replace(shop, price=Decimal(price))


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
        signer=SignerAddress(url, secret)
        if (url := env.get("TILLKEEPER_SIGNER_URL"))
        and (secret := env.get("TILLKEEPER_SIGNER_SECRET"))
        else None,
        signers=_read_signers(env.get("TILLKEEPER_SIGNERS_FILE")),
        nodes=nodes,
        webhook_key=_read_secret(env.get("TILLKEEPER_WEBHOOK_KEY_FILE")),
        private_webhooks=env.get("TILLKEEPER_PRIVATE_WEBHOOKS", "") == "yes",
        checks_per_second=int(env.get("TILLKEEPER_CHECKS_PER_SECOND", "50")),
        paid_checks=_read_shop(env),
        sanctions_within=timedelta(days=float(days))
        if (days := env.get("TILLKEEPER_SANCTIONS_DAYS"))
        else None,
        metrics_port=int(port) if (port := env.get("TILLKEEPER_METRICS_PORT")) else None,
        usd_per_hour=float(price) if (price := env.get("TILLKEEPER_USD_PER_HOUR")) else None,
    )
