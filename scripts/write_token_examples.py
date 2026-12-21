"""Write the token examples that both token readers are tested against.

The key is made from a fixed sentence, so anyone can rebuild the file. It protects nothing.
"""

import base64
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tillkeeper.contracts import ApprovalToken, issue_token

OUT = Path(__file__).parent.parent / "tests/data/tokens.json"
START = int(datetime(2026, 12, 21, 12, 0, tzinfo=UTC).timestamp())


def test_key(sentence: str) -> Ed25519PrivateKey:
    """Make a throwaway key from a sentence."""
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(sentence.encode()).digest())


def b64(data: bytes) -> str:
    """Encode as base64url without padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sign_raw(payload: bytes, key: Ed25519PrivateKey, prefix: str = "tk1") -> str:
    """Sign any bytes, so that wrong payloads can be tested with a good signature."""
    signed = f"{prefix}.{b64(payload)}"
    return f"{signed}.{b64(key.sign(signed.encode()))}"


def build() -> dict[str, object]:
    """Build every example."""
    key, other = test_key("tillkeeper example key"), test_key("someone else")
    token = ApprovalToken(
        token_id="tok_1",  # noqa: S106 - an ID, not a secret
        decision_id="dec_1",
        owner="acme",
        agent="research-bot",
        network="eip155:84532",
        asset="0x036cbd53842c5426634e7929541ec2318f3dcf7e",
        payee="0x" + "ab" * 20,
        amount=12500,
        resource_hash=hashlib.sha256(b"https://seller.example/report").hexdigest(),
        issued_at=START,
        expires_at=START + 60,
    )
    good = issue_token(token, key)
    fields = token.model_dump(mode="json")
    head, payload, signature = good.split(".")
    dearer = b64(json.dumps(fields | {"amount": "99999999"}).encode())

    def raw(**changes: object) -> str:
        return sign_raw(json.dumps(fields | changes).encode(), key)

    short = {name: value for name, value in fields.items() if name != "payee"}
    cases = [
        ("valid at the first second", good, 0, "ok"),
        ("valid at the last second", good, 59, "ok"),
        ("expired", good, 60, "token_expired"),
        ("dated in the future", good, -1, "token_expired"),
        ("payload changed after signing", f"{head}.{dearer}.{signature}", 0, "token_invalid"),
        ("signature changed", f"{head}.{payload}.{b64(bytes(64))}", 0, "token_invalid"),
        ("signature missing", f"{head}.{payload}.", 0, "token_invalid"),
        ("signed by another key", issue_token(token, other), 0, "token_invalid"),
        ("another version", sign_raw(json.dumps(fields).encode(), key, "tk2"), 0, "token_invalid"),
        ("an extra part", good + ".x", 0, "token_invalid"),
        ("padding added", good + "==", 0, "token_invalid"),
        ("a line break added", good + "\n", 0, "token_invalid"),
        ("empty", "", 0, "token_invalid"),
        ("too long", raw(payee="x" * 4096), 0, "token_invalid"),
        ("an extra field", raw(admin=True), 0, "token_invalid"),
        ("a missing field", sign_raw(json.dumps(short).encode(), key), 0, "token_invalid"),
        ("amount as a number", raw(amount=1.5), 0, "token_invalid"),
        ("amount of zero", raw(amount="0"), 0, "token_invalid"),
        ("negative amount", raw(amount="-5"), 0, "token_invalid"),
        ("time as text", raw(expires_at="tomorrow"), 0, "token_invalid"),
        ("not an object", sign_raw(b"[]", key), 0, "token_invalid"),
        ("not JSON", sign_raw(b"\xff", key), 0, "token_invalid"),
    ]
    return {
        "public_key": b64(key.public_key().public_bytes_raw()),
        "payment": fields,
        "cases": [
            {"name": name, "token": text, "now": START + offset, "expect": expect}
            for name, text, offset, expect in cases
        ],
    }


if __name__ == "__main__":
    OUT.write_text(json.dumps(build(), indent=2) + "\n")
