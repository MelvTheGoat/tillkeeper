"""Read an approval token.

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


def _decode(text: str) -> bytes:
    data = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    if base64.urlsafe_b64encode(data).rstrip(b"=").decode() != text:
        raise ValueError("not the one correct way to write these bytes")
    return data


def _parse(payload: bytes) -> Token:
    data = json.loads(payload)
    if not isinstance(data, dict) or data.keys() != {f.name for f in fields(Token)}:
        raise ValueError("wrong fields")
    for field in fields(Token):
        if type(data[field.name]) is not field.type:
            raise ValueError(f"wrong type for {field.name}")
    if not re.fullmatch(r"[1-9][0-9]{0,30}", data["amount"]):
        raise ValueError("wrong amount")
    return Token(**data)


def read_token(text: str, key: Ed25519PublicKey, now: float) -> Token:
    """Check the signature first, then the content, then the time."""
    parts = text.split(".") if len(text) <= MAX_LENGTH else []
    if len(parts) != 3 or parts[0] != PREFIX:
        raise TokenInvalid
    try:
        key.verify(_decode(parts[2]), f"{PREFIX}.{parts[1]}".encode())
        token = _parse(_decode(parts[1]))
    except (InvalidSignature, ValueError) as error:
        raise TokenInvalid from error
    if not token.issued_at <= now < token.expires_at:
        raise TokenExpired
    return token
