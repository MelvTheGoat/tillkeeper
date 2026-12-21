"""The approval token, as the main package reads it."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from tillkeeper.contracts import PaymentRequest, TokenError, issue_token, read_token, token_for
from tillkeeper.contracts.token import _decode, hash_resource

EXAMPLES: dict[str, Any] = json.loads((Path(__file__).parent / "data/tokens.json").read_text())
KEY = Ed25519PublicKey.from_public_bytes(_decode(EXAMPLES["public_key"]))


@pytest.mark.parametrize("case", EXAMPLES["cases"], ids=lambda c: c["name"])
def test_examples(case: dict[str, Any]) -> None:
    now = datetime.fromtimestamp(case["now"], UTC)
    if case["expect"] == "ok":
        token = read_token(case["token"], KEY, now)
        assert token.model_dump(mode="json") == EXAMPLES["payment"]
    else:
        with pytest.raises(TokenError) as caught:
            read_token(case["token"], KEY, now)
        assert caught.value.code == case["expect"]


def test_a_token_is_tied_to_the_exact_payment(request_: PaymentRequest) -> None:
    start = datetime(2026, 12, 21, 12, tzinfo=UTC)
    end = start + timedelta(minutes=1)
    token = token_for(
        request_,
        token_id="tok_1",  # noqa: S106 - an ID, not a secret
        decision_id="dec_1",
        issued_at=start,
        expires_at=end,
    )
    for field in ("owner", "agent", "network", "asset", "payee", "amount"):
        assert getattr(token, field) == getattr(request_, field)
    assert token.resource_hash == hash_resource("https://seller.example/report")
    key = Ed25519PrivateKey.generate()
    text = issue_token(token, key)
    assert read_token(text, key.public_key(), start) == token
    assert "seller.example" not in _decode(text.split(".")[1]).decode()
