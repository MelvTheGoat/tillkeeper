"""Public keys that an owner writes into the policy."""

import base64
import binascii

from cryptography.hazmat.primitives.asymmetric.ec import (
    SECP256R1,
    EllipticCurvePublicKey,
    EllipticCurvePublicNumbers,
)


def from_base64url(text: str) -> bytes:
    """Read base64url without padding. Only one way to write a value is accepted."""
    try:
        raw = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValueError("is not base64url") from error
    if to_base64url(raw) != text:
        raise ValueError("is not base64url")
    return raw


def to_base64url(raw: bytes) -> str:
    """Write bytes as base64url without padding."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def p256_key(x: str, y: str) -> EllipticCurvePublicKey:
    """Build a public key on the curve P-256 from its two numbers, as in a JSON Web Key."""
    raw = [from_base64url(value) for value in (x, y)]
    if any(len(one) != 32 for one in raw):
        raise ValueError("must be 32 bytes")
    numbers = [int.from_bytes(one) for one in raw]
    return EllipticCurvePublicNumbers(numbers[0], numbers[1], SECP256R1()).public_key()
