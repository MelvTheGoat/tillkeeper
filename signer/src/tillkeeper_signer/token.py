"""Read an approval token or an allowance.

This is the signer's own copy, kept short on purpose. The format is described in
`docs/contracts.md`. The main package has another copy, and both are tested against the same
examples in `tests/data/tokens.json`.
"""

import base64
import json
import re
from dataclasses import dataclass, fields

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

PREFIX = "tk1"
MAX_LENGTH = 4096
ALLOWANCE_PREFIX = "al1"
MAX_ALLOWANCE_LENGTH = 8192


class TokenInvalid(Exception):
    """The token was not made by Tillkeeper, or was changed."""


class TokenExpired(Exception):
    """The token is too old, or is dated in the future."""


@dataclass(frozen=True)
class Token:
    """The one payment this token allows."""

    token_id: str
    decision_id: str
    owner: str
    agent: str
    network: str
    asset: str
    payee: str
    amount: str
    resource_hash: str
    issued_at: int
    expires_at: int


@dataclass(frozen=True)
class Allowance:
    """Small payments to known payees, for when Tillkeeper cannot be reached."""

    allowance_id: str
    owner: str
    agent: str
    network: str
    asset: str
    payees: list[str]
    per_payment: str
    """The most for one payment, in the smallest unit."""
    total: str
    """The most for all payments from allowances of this owner in any 24 hours."""
    issued_at: int
    expires_at: int


def _decode(text: str) -> bytes:
    data = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    if base64.urlsafe_b64encode(data).rstrip(b"=").decode() != text:
        raise ValueError("not the one correct way to write these bytes")
    return data


def _parse[T: (Token, Allowance)](kind: type[T], payload: bytes) -> T:
    data = json.loads(payload)
    if not isinstance(data, dict) or data.keys() != {f.name for f in fields(kind)}:
        raise ValueError("wrong fields")
    for field in fields(kind):
        wanted = list if field.name == "payees" else field.type
        if type(data[field.name]) is not wanted:
            raise ValueError(f"wrong type for {field.name}")
        if field.name in ("amount", "per_payment", "total") and not is_units(data[field.name]):
            raise ValueError("wrong amount")
    if not all(isinstance(payee, str) for payee in data.get("payees", [])):
        raise ValueError("wrong payee")
    return kind(**data)


def is_units(text: str) -> bool:
    """Say if this is a whole number above zero, written in the one correct way."""
    return re.fullmatch(r"[1-9][0-9]{0,30}", text) is not None


def _read[T: (Token, Allowance)](
    kind: type[T], prefix: str, longest: int, text: str, key: Ed25519PublicKey, now: float
) -> T:
    """Check the signature first, then the content, then the time."""
    parts = text.split(".") if len(text) <= longest else []
    if len(parts) != 3 or parts[0] != prefix:
        raise TokenInvalid
    try:
        key.verify(_decode(parts[2]), f"{prefix}.{parts[1]}".encode())
        found = _parse(kind, _decode(parts[1]))
    except (InvalidSignature, ValueError) as error:
        raise TokenInvalid from error
    if not found.issued_at <= now < found.expires_at:
        raise TokenExpired
    return found


def read_token(text: str, key: Ed25519PublicKey, now: float) -> Token:
    """Read an approval token."""
    return _read(Token, PREFIX, MAX_LENGTH, text, key, now)


def read_allowance(text: str, key: Ed25519PublicKey, now: float) -> Allowance:
    """Read an allowance."""
    return _read(Allowance, ALLOWANCE_PREFIX, MAX_ALLOWANCE_LENGTH, text, key, now)
