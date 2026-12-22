"""The signer signs one exact payment per token, and nothing else."""

import base64
import hashlib
import json
import threading
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_utils.address import to_checksum_address
from tillkeeper_signer.app import make_app
from tillkeeper_signer.signer import (
    _TRANSFER,
    DOMAINS,
    LONGEST_SIGNATURE,
    Domain,
    Payment,
    Refused,
    Signer,
    UsedTokens,
)

NOW = 1_800_000_000
TOKEN_KEY = Ed25519PrivateKey.generate()
WALLET = Account.create()
PAYMENT = Payment(
    network="eip155:84532",
    asset="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    payee="0x" + "AB" * 20,
    amount="12500",
    resource="https://seller.example/report",
    max_timeout_seconds=60,
)


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def token(key: Ed25519PrivateKey = TOKEN_KEY, **changes: Any) -> str:
    fields = {
        "token_id": "tok_1",
        "decision_id": "dec_1",
        "owner": "acme",
        "agent": "research-bot",
        "network": "eip155:84532",
        "asset": "0x036cbd53842c5426634e7929541ec2318f3dcf7e",
        "payee": "0x" + "ab" * 20,
        "amount": "12500",
        "resource_hash": hashlib.sha256(b"https://seller.example/report").hexdigest(),
        "issued_at": NOW,
        "expires_at": NOW + 60,
    }
    signed = f"tk1.{b64(json.dumps(fields | changes).encode())}"
    return f"{signed}.{b64(key.sign(signed.encode()))}"


def changed(**changes: Any) -> Payment:
    return Payment(**{**vars(PAYMENT), **changes})


@pytest.fixture
def signer(tmp_path: Path) -> Iterator[Signer]:
    with closing(UsedTokens(tmp_path / "tokens.db")) as used:
        yield Signer(WALLET, TOKEN_KEY.public_key(), used, clock=lambda: NOW + 1)


def test_the_signature_is_for_exactly_what_was_approved(signer: Signer) -> None:
    result = signer.sign(token(), PAYMENT)
    message = result["authorization"]
    assert message["to"] == to_checksum_address("0x" + "ab" * 20)
    assert message["value"] == "12500"
    assert message["from"] == WALLET.address
    assert int(message["validBefore"]) == NOW + 61
    typed = encode_typed_data(
        {"name": "USDC", "version": "2", "chainId": 84532, "verifyingContract": PAYMENT.asset},
        {"TransferWithAuthorization": _TRANSFER},
        message
        | {k: int(message[k]) for k in ("value", "validAfter", "validBefore")}
        | {"nonce": bytes.fromhex(message["nonce"][2:])},
    )
    assert Account.recover_message(typed, signature=result["signature"]) == WALLET.address


@pytest.mark.parametrize(
    "change",
    [
        {"payee": "0x" + "cd" * 20},
        {"amount": "12501"},
        {"amount": "012500"},
        {"amount": "12500.0"},
        {"asset": "0x" + "12" * 20},
        {"network": "eip155:8453"},
        {"resource": "https://seller.example/other"},
        {"resource": None},
    ],
)
def test_any_change_to_the_payment_is_refused(signer: Signer, change: dict[str, Any]) -> None:
    with pytest.raises(Refused, match="token_mismatch"):
        signer.sign(token(), Payment(**{**vars(PAYMENT), **change}))
    assert signer.sign(token(), PAYMENT), "a refused try does not use up the token"


def test_a_token_works_once_even_with_many_tries_at_once(signer: Signer) -> None:
    results: list[str] = []

    def attempt() -> None:
        try:
            signer.sign(token(), PAYMENT)
            results.append("signed")
        except Refused as refused:
            results.append(refused.code)

    threads = [threading.Thread(target=attempt) for _ in range(30)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["signed"] + ["token_used"] * 29


def test_a_token_stays_used_after_a_restart(tmp_path: Path) -> None:
    def sign_after_a_start() -> None:
        with closing(UsedTokens(tmp_path / "tokens.db")) as used:
            signer = Signer(WALLET, TOKEN_KEY.public_key(), used, clock=lambda: NOW + 1)
            signer.sign(token(), PAYMENT)

    sign_after_a_start()
    with pytest.raises(Refused, match="token_used"):
        sign_after_a_start()


def test_an_expired_or_forged_token_is_refused(signer: Signer) -> None:
    with pytest.raises(Refused, match="token_expired"):
        signer.sign(token(expires_at=NOW + 1), PAYMENT)
    with pytest.raises(Refused, match="token_invalid"):
        signer.sign(token(Ed25519PrivateKey.generate()), PAYMENT)


def test_asking_about_an_unused_token_cancels_it(signer: Signer) -> None:
    assert signer.look_up("tok_1")["used"] is False
    with pytest.raises(Refused, match="token_used"):
        signer.sign(token(), PAYMENT)


def test_a_used_token_can_be_looked_up(signer: Signer) -> None:
    signed = signer.sign(token(), PAYMENT)["authorization"]
    found = signer.look_up("tok_1")
    assert found["used"] is True
    assert (found["nonce"], found["payer"]) == (signed["nonce"], WALLET.address)
    assert found["valid_before"] == int(signed["validBefore"])


def test_a_signature_never_lives_longer_than_the_core_service_expects(signer: Signer) -> None:
    slow = Payment(**{**vars(PAYMENT), "max_timeout_seconds": 10**9})
    message = signer.sign(token(), slow)["authorization"]
    assert int(message["validBefore"]) == NOW + 1 + LONGEST_SIGNATURE


def test_the_price_may_go_down_but_not_up(signer: Signer) -> None:
    """A seller can lower the price while a person thinks about it."""
    with pytest.raises(Refused, match="token_mismatch"):
        signer.sign(token(), changed(amount="12501"))
    assert signer.sign(token(), changed(amount="12000"))["authorization"]["value"] == "12000"


@pytest.mark.parametrize("amount", ["0", "-1", "012500", "1e3", "12500 ", "+5", "١٢", ""])
def test_an_odd_amount_is_refused(signer: Signer, amount: str) -> None:
    with pytest.raises(Refused, match="token_mismatch"):
        signer.sign(token(), changed(amount=amount))


def test_it_refuses_to_run_on_a_network_with_real_money(tmp_path: Path) -> None:
    real = {**DOMAINS, ("eip155:8453", "0x" + "1" * 40): Domain("USD Coin", "2")}
    with (
        closing(UsedTokens(tmp_path / "t.db")) as used,
        pytest.raises(ValueError, match="test networks only"),
    ):
        Signer(WALLET, TOKEN_KEY.public_key(), used, domains=real)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("body", "code"),
    [
        (b"", 422),
        (b"[]", 422),
        (b"\xff", 422),
        (b"x" * 20_000, 422),
        (json.dumps({"payment": vars(PAYMENT)}).encode(), 422),
        (json.dumps({"token": token()}).encode(), 422),
        (json.dumps({"token": None, "payment": vars(PAYMENT)}).encode(), 422),
        (json.dumps({"token": "", "payment": vars(PAYMENT)}).encode(), 403),
        (json.dumps({"token": token(), "payment": vars(PAYMENT) | {"x": 1}}).encode(), 422),
        (json.dumps({"token": token(), "payment": vars(PAYMENT) | {"amount": 1}}).encode(), 422),
        (json.dumps({"token": token(), "payment": vars(PAYMENT)}).encode(), 200),
    ],
)
async def test_the_api_reads_requests_strictly(signer: Signer, body: bytes, code: int) -> None:
    transport = httpx.ASGITransport(app=make_app(signer, "core"))
    async with httpx.AsyncClient(transport=transport, base_url="http://signer") as http:
        assert (await http.post("/sign", content=body)).status_code == code


@pytest.mark.anyio
async def test_only_the_core_service_can_look_up_tokens(signer: Signer) -> None:
    transport = httpx.ASGITransport(app=make_app(signer, "core"))
    async with httpx.AsyncClient(transport=transport, base_url="http://signer") as http:
        assert (await http.post("/tokens/tok_1")).status_code == 401
        wrong = {"Authorization": "Bearer nope"}
        assert (await http.post("/tokens/tok_1", headers=wrong)).status_code == 401
        right = {"Authorization": "Bearer core"}
        assert (await http.post("/tokens/tok_1", headers=right)).json()["used"] is False
