"""The approval token, as the signer reads it."""

import base64
import json
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from tillkeeper_signer.token import TokenExpired, TokenInvalid, read_token

DATA = Path(__file__).parent.parent.parent / "tests/data/tokens.json"
EXAMPLES: dict[str, Any] = json.loads(DATA.read_text())
KEY = Ed25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(EXAMPLES["public_key"] + "="))
ERRORS = {"token_invalid": TokenInvalid, "token_expired": TokenExpired}


@pytest.mark.parametrize("case", EXAMPLES["cases"], ids=lambda c: c["name"])
def test_examples(case: dict[str, Any]) -> None:
    if case["expect"] == "ok":
        assert vars(read_token(case["token"], KEY, case["now"])) == EXAMPLES["payment"]
    else:
        with pytest.raises(ERRORS[case["expect"]]):
            read_token(case["token"], KEY, case["now"])
