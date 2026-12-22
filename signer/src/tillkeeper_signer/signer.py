"""Sign a payment, but only with a valid approval token for that payment.

If the owner wants it, small payments to known payees can also come from an allowance. It works
without the core service, so the signer itself counts what was spent from it.

The payment is an EIP-3009 transfer: a signed note that lets anyone move this much of a token from
our wallet to this payee, once, until a set time. x402 uses these notes on EVM blockchains.
"""

import hashlib
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from eth_account import Account
from eth_account.signers.local import LocalAccount
from eth_utils.address import to_checksum_address

from tillkeeper_signer.token import (
    Allowance,
    Token,
    TokenExpired,
    TokenInvalid,
    is_units,
    read_allowance,
    read_token,
)

LONGEST_SIGNATURE = 300
"""Seconds. The core service counts on this number when it sets money aside."""
DAY = 86_400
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
    retry_key: str | None = None
    """The same key never pays twice, not even once with a token and once from an allowance."""


@dataclass(frozen=True)
class _Signature:
    """The parts of a signature that do not depend on the payment."""

    payer: str
    nonce: str
    valid_after: int
    valid_before: int

    @property
    def token_id(self) -> str:
        """The name of a payment that had no token."""
        return f"tok_{self.nonce[2:26]}"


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
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS allowance_payments (number INTEGER PRIMARY KEY"
            " AUTOINCREMENT, token_id TEXT UNIQUE, owner TEXT, agent TEXT, network TEXT,"
            " asset TEXT, payee TEXT, amount TEXT, resource_hash TEXT, at INTEGER,"
            " valid_before INTEGER, told INTEGER NOT NULL DEFAULT 0)"
        )
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS allowance_by_owner ON allowance_payments (owner, at)"
        )
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS paid_keys (owner TEXT, agent TEXT, retry_key TEXT,"
            " PRIMARY KEY (owner, agent, retry_key)) WITHOUT ROWID"
        )

    def close(self) -> None:
        """Close the file."""
        self._db.close()

    @contextmanager
    def _step(self) -> Iterator[None]:
        """Do everything inside as one step. If anything is refused, nothing is kept."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def _write_down(
        self, token_id: str, about: Token | Allowance, payment: Payment, signature: _Signature
    ) -> None:
        """Note what is signed. A token pays once, and so does a retry key."""
        done = self._db.execute(
            "INSERT INTO tokens VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            (
                token_id,
                signature.payer,
                about.asset,
                about.network,
                signature.nonce,
                signature.valid_before,
            ),
        )
        new = done.rowcount == 1
        if new and payment.retry_key is not None:
            done = self._db.execute(
                "INSERT INTO paid_keys VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                (about.owner, about.agent, payment.retry_key),
            )
            new = done.rowcount == 1
        if not new:
            raise Refused("token_used")

    def use(self, token: Token, payment: Payment, signature: _Signature) -> None:
        """Write the token down before anything is signed. Refuse it if it was used before."""
        with self._step():
            self._write_down(token.token_id, token, payment, signature)

    def use_allowance(
        self, allowance: Allowance, payment: Payment, signature: _Signature, now: int
    ) -> None:
        """Count a payment from an allowance before it is signed. Refuse it if too little is left.

        All allowances of one owner count together, so a new one does not give more money.
        """
        with self._step():
            rows = self._db.execute(
                "SELECT amount FROM allowance_payments WHERE owner = ? AND at > ?",
                (allowance.owner, now - DAY),
            )
            if sum(int(row[0]) for row in rows) + int(payment.amount) > int(allowance.total):
                raise Refused("allowance_used_up")
            self._write_down(signature.token_id, allowance, payment, signature)
            self._db.execute(
                "INSERT INTO allowance_payments (token_id, owner, agent, network, asset, payee,"
                " amount, resource_hash, at, valid_before) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    signature.token_id,
                    allowance.owner,
                    allowance.agent,
                    allowance.network,
                    allowance.asset,
                    payment.payee.lower(),
                    payment.amount,
                    _hash_resource(payment),
                    now,
                    signature.valid_before,
                ),
            )

    def tell(self, recorded: int) -> list[dict[str, Any]]:
        """List payments from allowances that the core service does not know yet, oldest first.

        `recorded` is the number of the last one that it has recorded. Until then we keep telling.
        """
        with self._lock:
            self._db.execute(
                "UPDATE allowance_payments SET told = 1 WHERE told = 0 AND number <= ?",
                (recorded,),
            )
            found = self._db.execute(
                "SELECT number, token_id, owner, agent, network, asset, payee, amount,"
                " resource_hash, at, valid_before FROM allowance_payments WHERE told = 0"
                " ORDER BY number LIMIT 100"
            )
            names = [column[0] for column in found.description]
            return [dict(zip(names, row, strict=True)) for row in found]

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


def _hash_resource(payment: Payment) -> str:
    return hashlib.sha256((payment.resource or "").encode()).hexdigest()


def _matches(token: Token, payment: Payment) -> bool:
    """Say if this is the payment that was approved. It may cost less, but not more.

    A seller can lower the price while a person thinks about it.
    """
    return (
        token.network == payment.network
        and token.asset == payment.asset.lower()
        and token.payee == payment.payee.lower()
        and is_units(payment.amount)
        and int(payment.amount) <= int(token.amount)
        and token.resource_hash == _hash_resource(payment)
    )


def _is_allowed(allowance: Allowance, payment: Payment) -> bool:
    return (
        allowance.network == payment.network
        and allowance.asset == payment.asset.lower()
        and payment.payee.lower() in allowance.payees
        and is_units(payment.amount)
        and int(payment.amount) <= int(allowance.per_payment)
    )


def _read[T](
    read: Callable[[str, Ed25519PublicKey, float], T], text: str, key: Ed25519PublicKey, now: float
) -> T:
    try:
        return read(text, key, now)
    except TokenInvalid as error:
        raise Refused("token_invalid") from error
    except TokenExpired as error:
        raise Refused("token_expired") from error


class Signer:
    """Holds the wallet key. The key never leaves this object."""

    def __init__(
        self,
        account: LocalAccount,
        token_key: Ed25519PublicKey,
        used: UsedTokens,
        *,
        owners: Collection[str] | None = None,
        domains: Mapping[tuple[str, str], Domain] = DOMAINS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """Set up. `owners` may spend from this wallet. None means every owner of the service."""
        unsafe = {network for network, _ in domains} - TEST_NETWORKS
        if unsafe:
            raise ValueError(f"this signer works on test networks only, not {sorted(unsafe)}")
        self._account = account
        self._token_key = token_key
        self._used = used
        self._owners = owners
        self._domains = domains
        self._clock = clock

    @property
    def address(self) -> str:
        """The wallet's public address."""
        return str(self._account.address)

    def sign(self, token_text: str, payment: Payment) -> dict[str, Any]:
        """Check everything, use up the token, then sign."""
        now = self._clock()
        token = _read(read_token, token_text, self._token_key, now)
        if not _matches(token, payment):
            raise Refused("token_mismatch")
        signature = self._new_signature(token, payment, now)
        self._used.use(token, payment, signature)
        return self._sign(token, payment, signature)

    def sign_from_allowance(self, text: str, payment: Payment) -> dict[str, Any]:
        """Check that the allowance covers this payment, count it, then sign."""
        now = self._clock()
        allowance = _read(read_allowance, text, self._token_key, now)
        if payment.retry_key is None:
            raise Refused("invalid_request")
        if not _is_allowed(allowance, payment):
            raise Refused("not_in_allowance")
        signature = self._new_signature(allowance, payment, now)
        self._used.use_allowance(allowance, payment, signature, int(now))
        return self._sign(allowance, payment, signature)

    def _new_signature(self, about: Token | Allowance, payment: Payment, now: float) -> _Signature:
        # The core service signs tokens for all its owners. This wallet belongs to some of them.
        if self._owners is not None and about.owner not in self._owners:
            raise Refused("wrong_owner")
        if (about.network, about.asset) not in self._domains:
            raise Refused("token_mismatch")
        life = min(payment.max_timeout_seconds, LONGEST_SIGNATURE)
        if life < 1:
            raise Refused("invalid_request")
        nonce = "0x" + secrets.token_hex(32)
        return _Signature(self.address, nonce, int(now) - CLOCK_SLACK, int(now) + life)

    def _sign(
        self, about: Token | Allowance, payment: Payment, signature: _Signature
    ) -> dict[str, Any]:
        domain = self._domains[about.network, about.asset]
        message = {
            "from": signature.payer,
            "to": to_checksum_address(payment.payee),  # Some x402 services accept only this form.
            "value": payment.amount,
            "validAfter": str(signature.valid_after),
            "validBefore": str(signature.valid_before),
            "nonce": signature.nonce,
        }
        signed = self._account.sign_typed_data(
            domain_data={
                "name": domain.name,
                "version": domain.version,
                "chainId": int(about.network.split(":")[1]),
                "verifyingContract": about.asset,
            },
            message_types={"TransferWithAuthorization": _TRANSFER},
            message_data={
                **message,
                "value": int(payment.amount),
                "validAfter": signature.valid_after,
                "validBefore": signature.valid_before,
                "nonce": bytes.fromhex(signature.nonce[2:]),
            },
        )
        return {"signature": "0x" + bytes(signed.signature).hex(), "authorization": message}

    def look_up(self, owner: str, token_id: str) -> dict[str, Any]:
        """See UsedTokens.look_up. Another signer may have used a token of another owner."""
        if self._owners is not None and owner not in self._owners:
            raise Refused("wrong_owner")
        return self._used.look_up(token_id)

    def tell(self, recorded: int) -> list[dict[str, Any]]:
        """See UsedTokens.tell."""
        return self._used.tell(recorded)


def load_account(private_key: str) -> LocalAccount:
    """Read a wallet key."""
    account: LocalAccount = Account.from_key(private_key)
    return account
