"""The approval token: a short-lived, signed pass for one exact payment.

The format is `tk1.<payload>.<signature>`. Both parts are base64url. The signature is Ed25519 over
the text `tk1.<payload>`. There is one algorithm and no setting to change it, so nobody can ask
for a weaker one. The signer has its own copy of the reading code. Both are tested against
`tests/data/tokens.json`.
"""

import base64
import binascii
import hashlib
import json
from datetime import datetime
from typing import Annotated

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import Field, StringConstraints, ValidationError

from tillkeeper.contracts.errors import ErrorCode, TillkeeperError
from tillkeeper.contracts.payment import PaymentRequest
from tillkeeper.contracts.types import Contract, Name, Units

PREFIX = "tk1"
ALLOWANCE_PREFIX = "al1"
MAX_LENGTH = 4096
MOST_PAYEES = 40
"""An allowance with this many payees still fits into the signer's limit of 8,192 characters."""


class TokenError(TillkeeperError):
    """The token cannot be used."""


class ApprovalToken(Contract):
    """What an approval token says. Every field must match the payment being signed."""

    token_id: Name
    decision_id: Name
    owner: Name
    agent: Name
    network: str
    asset: str
    payee: str
    amount: Units
    resource_hash: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    """A hash, because a web address can hold private data."""
    issued_at: Annotated[int, Field(gt=0)]
    expires_at: Annotated[int, Field(gt=0)]


class Allowance(Contract):
    """Small payments to known payees, for when Tillkeeper cannot be reached.

    The format is `al1.<payload>.<signature>`, made in the same way as a token. The signer counts
    what was spent from it.
    """

    allowance_id: Name
    owner: Name
    agent: Name
    network: str
    asset: str
    payees: Annotated[tuple[str, ...], Field(min_length=1, max_length=MOST_PAYEES)]
    per_payment: Units
    total: Units
    """The most for all payments from allowances of this owner in any 24 hours."""
    issued_at: Annotated[int, Field(gt=0)]
    expires_at: Annotated[int, Field(gt=0)]


def hash_resource(resource: str | None) -> str:
    """Hash the resource address. A payment without one has its own fixed hash."""
    return hashlib.sha256((resource or "").encode()).hexdigest()


def token_for(
    request: PaymentRequest,
    *,
    token_id: str,
    decision_id: str,
    issued_at: datetime,
    expires_at: datetime,
) -> ApprovalToken:
    """Tie a token to the exact payment in the request."""
    return ApprovalToken(
        token_id=token_id,
        decision_id=decision_id,
        owner=request.owner,
        agent=request.agent,
        network=request.network,
        asset=request.asset,
        payee=request.payee,
        amount=request.amount,
        resource_hash=hash_resource(request.resource),
        issued_at=int(issued_at.timestamp()),
        expires_at=int(expires_at.timestamp()),
    )


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _decode(text: str) -> bytes:
    data = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    if _encode(data) != text:
        raise ValueError("not the one correct way to write these bytes")
    return data


def issue_token(token: ApprovalToken, key: Ed25519PrivateKey) -> str:
    """Sign a token."""
    return _issue(PREFIX, token, key)


def issue_allowance(allowance: Allowance, key: Ed25519PrivateKey) -> str:
    """Sign an allowance."""
    return _issue(ALLOWANCE_PREFIX, allowance, key)


def _issue(prefix: str, content: Contract, key: Ed25519PrivateKey) -> str:
    payload = json.dumps(content.model_dump(mode="json"), separators=(",", ":"), sort_keys=True)
    signed = f"{prefix}.{_encode(payload.encode())}"
    return f"{signed}.{_encode(key.sign(signed.encode()))}"


def read_token(text: str, key: Ed25519PublicKey, now: datetime) -> ApprovalToken:
    """Check the signature and the time, then return what the token says."""
    parts = text.split(".") if len(text) <= MAX_LENGTH else []
    if len(parts) != 3 or parts[0] != PREFIX:
        raise TokenError(ErrorCode.TOKEN_INVALID)
    try:
        key.verify(_decode(parts[2]), f"{PREFIX}.{parts[1]}".encode())
        token = ApprovalToken.model_validate_json(_decode(parts[1]))
    except (InvalidSignature, ValidationError, ValueError, binascii.Error) as error:
        raise TokenError(ErrorCode.TOKEN_INVALID) from error
    if not token.issued_at <= now.timestamp() < token.expires_at:
        raise TokenError(ErrorCode.TOKEN_EXPIRED)
    return token
