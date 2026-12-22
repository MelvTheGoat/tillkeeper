"""Sign a payment, but only with a valid approval token for that exact payment.

The payment is an EIP-3009 transfer: a signed note that lets anyone move this much of a token from
our wallet to this payee, once, until a set time. x402 uses these notes on EVM blockchains.
"""

import hashlib
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from eth_account import Account
from eth_account.signers.local import LocalAccount
from eth_utils.address import to_checksum_address

from tillkeeper_signer.token import Token, TokenExpired, TokenInvalid, read_token

LONGEST_SIGNATURE = 300
"""Seconds. The core service counts on this number when it sets money aside."""
CLOCK_SLACK = 60
"""Seconds by which the seller's clock may be behind ours."""
TEST_NETWORKS = frozenset({"eip155:84532", "eip155:31337"})
"""Base Sepolia, and a local test chain. This signer refuses every other network."""

_TRANSFER = [
    {"name": "from", "type": "address"},
    {"name": "to", "type": "address"},
    {"name": "value", "type": "uint256"},
    {"name": "validAfter", "type": "uint256"},
    {"name": "validBefore", "type": "uint256"},
    {"name": "nonce", "type": "bytes32"},
]


class Refused(Exception):
    """The signer will not sign. The code matches the error codes of the core service."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Payment:
    """What the caller wants signed."""

    network: str
    asset: str
    payee: str
    amount: str
    resource: str | None
    max_timeout_seconds: int


@dataclass(frozen=True)
class Domain:
    """The name and version a token contract uses in signatures."""

    name: str
    version: str


BASE_SEPOLIA_USDC = ("eip155:84532", "0x036cbd53842c5426634e7929541ec2318f3dcf7e")
DOMAINS: Mapping[tuple[str, str], Domain] = {BASE_SEPOLIA_USDC: Domain("USDC", "2")}


class UsedTokens:
    """Remembers every token, so that each works once, even after a crash or restart."""

    def __init__(self, path: Path | str) -> None:
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._lock = threading.Lock()
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = FULL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS tokens (token_id TEXT PRIMARY KEY, payer TEXT, asset TEXT,"
            " network TEXT, nonce TEXT, valid_before INTEGER)"
        )

    def close(self) -> None:
        """Close the file."""
        self._db.close()

    def use(self, token: Token, payer: str, nonce: str, valid_before: int) -> bool:
        """Write the token down before anything is signed. Returns False if it was used before."""
        row = (token.token_id, payer, token.asset, token.network, nonce, valid_before)
        with self._lock:
            done = self._db.execute(
                "INSERT INTO tokens VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING", row
            )
            return done.rowcount == 1

    def look_up(self, token_id: str) -> dict[str, Any]:
        """Say what a token was used for. An unused token is cancelled, so it can never be used."""
        with self._lock:
            self._db.execute(
                "INSERT INTO tokens (token_id) VALUES (?) ON CONFLICT DO NOTHING", (token_id,)
            )
            row = self._db.execute(
                "SELECT payer, asset, network, nonce, valid_before FROM tokens WHERE token_id = ?",
                (token_id,),
            ).fetchone()
        names = ("payer", "asset", "network", "nonce", "valid_before")
        return {"used": row[0] is not None, **dict(zip(names, row, strict=True))}


def _matches(token: Token, payment: Payment) -> bool:
    """Say if this is the payment that was approved. It may cost less, but not more.

    A seller can lower the price while a person thinks about it.
    """
    resource_hash = hashlib.sha256((payment.resource or "").encode()).hexdigest()
    return bool(
        token.network == payment.network
        and token.asset == payment.asset.lower()
        and token.payee == payment.payee.lower()
        and re.fullmatch(r"[1-9][0-9]{0,30}", payment.amount)
        and int(payment.amount) <= int(token.amount)
        and token.resource_hash == resource_hash
    )


class Signer:
    """Holds the wallet key. The key never leaves this object."""

    def __init__(
        self,
        account: LocalAccount,
        token_key: Ed25519PublicKey,
        used: UsedTokens,
        *,
        domains: Mapping[tuple[str, str], Domain] = DOMAINS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        unsafe = {network for network, _ in domains} - TEST_NETWORKS
        if unsafe:
            raise ValueError(f"this signer works on test networks only, not {sorted(unsafe)}")
        self._account = account
        self._token_key = token_key
        self._used = used
        self._domains = domains
        self._clock = clock

    @property
    def address(self) -> str:
        """The wallet's public address."""
        return str(self._account.address)

    def sign(self, token_text: str, payment: Payment) -> dict[str, Any]:
        """Check everything, use up the token, then sign."""
        now = self._clock()
        try:
            token = read_token(token_text, self._token_key, now)
        except TokenInvalid as error:
            raise Refused("token_invalid") from error
        except TokenExpired as error:
            raise Refused("token_expired") from error
        domain = self._domains.get((token.network, token.asset))
        if domain is None or not _matches(token, payment):
            raise Refused("token_mismatch")
        life = min(payment.max_timeout_seconds, LONGEST_SIGNATURE)
        if life < 1:
            raise Refused("invalid_request")
        nonce = "0x" + secrets.token_hex(32)
        valid_before = int(now) + life
        if not self._used.use(token, self.address, nonce, valid_before):
            raise Refused("token_used")
        message = {
            "from": self.address,
            "to": to_checksum_address(token.payee),  # Some x402 services accept only this form.
            "value": payment.amount,
            "validAfter": str(int(now) - CLOCK_SLACK),
            "validBefore": str(valid_before),
            "nonce": nonce,
        }
        signed = self._account.sign_typed_data(
            domain_data={
                "name": domain.name,
                "version": domain.version,
                "chainId": int(token.network.split(":")[1]),
                "verifyingContract": token.asset,
            },
            message_types={"TransferWithAuthorization": _TRANSFER},
            message_data={
                **message,
                "value": int(payment.amount),
                "validAfter": int(now) - CLOCK_SLACK,
                "validBefore": valid_before,
                "nonce": bytes.fromhex(nonce[2:]),
            },
        )
        return {"signature": "0x" + bytes(signed.signature).hex(), "authorization": message}

    def look_up(self, token_id: str) -> dict[str, Any]:
        """See UsedTokens.look_up."""
        return self._used.look_up(token_id)


def load_account(private_key: str) -> LocalAccount:
    """Read a wallet key."""
    account: LocalAccount = Account.from_key(private_key)
    return account
