"""Writes AP2 mandates for tests: good ones, and ones that somebody has tampered with."""

import base64
import hashlib
import json
import secrets
from collections.abc import Mapping
from typing import Any

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.hashes import SHA256

from tillkeeper.contracts.policy import MandateKey

NOW = 1_798_000_000
SHOP = {"id": "shop-1", "name": "A shop"}


def b64(raw: bytes) -> str:
    """Write bytes as base64url."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def digest(text: str) -> str:
    """Return the hash of a text, the way SD-JWT writes it."""
    return b64(hashlib.sha256(text.encode()).digest())


class Signer:
    """Somebody with a key."""

    def __init__(self, kid: str = "person-1") -> None:
        self.kid, self._key = kid, ec.generate_private_key(ec.SECP256R1())
        numbers = self._key.public_key().public_numbers()
        self.x, self.y = b64(numbers.x.to_bytes(32)), b64(numbers.y.to_bytes(32))

    @property
    def jwk(self) -> dict[str, str]:
        """The public key, as others see it."""
        return {"kty": "EC", "crv": "P-256", "x": self.x, "y": self.y}

    @property
    def trusted(self) -> MandateKey:
        """The key as an owner writes it into the policy."""
        return MandateKey(kid=self.kid, x=self.x, y=self.y)

    def sign(self, payload: Mapping[str, Any], **header: Any) -> str:
        """Write a signed JWT."""
        head = {"alg": "ES256", "typ": "dc+sd-jwt", "kid": self.kid, **header}
        text = ".".join(b64(json.dumps(part).encode()) for part in (head, payload))
        r, s = decode_dss_signature(self._key.sign(text.encode(), ec.ECDSA(SHA256())))
        return f"{text}.{b64(r.to_bytes(32) + s.to_bytes(32))}"


def shown(value: Any, name: str | None = None) -> tuple[str, str]:
    """Hide a claim behind its hash. Returns the hash, and the text that shows the claim again."""
    parts = [secrets.token_urlsafe(16), *([name] if name else []), value]
    text = b64(json.dumps(parts).encode())
    return digest(text), text


def closed(**changes: Any) -> dict[str, Any]:
    """Return the claims of a mandate for one payment of 5 dollars."""
    claims = {
        "vct": "mandate.payment.1",
        "transaction_id": digest("a shopping basket"),
        "payee": SHOP,
        "payment_amount": {"amount": 500, "currency": "USD"},
        "payment_instrument": {"id": "card-1", "type": "card"},
        "iat": NOW - 10,
        "exp": NOW + 600,
    }
    return {k: v for k, v in (claims | changes).items() if v is not None}


def opened(agent: Signer, *limits: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """Return the claims with which a person gives an agent some room."""
    claims = {
        "vct": "mandate.payment.open.1",
        "constraints": list(limits),
        "cnf": {"jwk": agent.jwk},
        "iat": NOW - 60,
        "exp": NOW + 3600,
    }
    return {k: v for k, v in (claims | changes).items() if v is not None}


def direct(person: Signer, claims: Mapping[str, Any]) -> str:
    """A person signs one payment."""
    return person.sign(claims) + "~"


def follow(before: str, agent: Signer, claims: Mapping[str, Any], **changes: Any) -> str:
    """The agent adds a part to a chain. `before` ends with "~"."""
    fingerprint, text = shown(claims)
    last = before.rpartition("~~")[2]
    payload = {
        "iat": NOW - 10,
        "aud": "credential-provider",
        "nonce": "n",
        "sd_hash": digest(last),
        "delegate_payload": [{"...": fingerprint}],
    }
    typ = "kb+sd-jwt" if "open" not in str(claims.get("vct")) else "kb-sd-jwt+kb"
    payload = {k: v for k, v in (payload | changes).items() if v is not None}
    return f"{before}~{agent.sign(payload, typ=typ)}~{text}~"


def chain(person: Signer, agent: Signer, *limits: dict[str, Any], **changes: Any) -> str:
    """A person sets limits, and the agent signs one payment."""
    return follow(direct(person, opened(agent, *limits)), agent, closed(**changes))
