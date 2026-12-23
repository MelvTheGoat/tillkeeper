"""The signer signs one exact payment per token, and nothing else."""

import base64
import hashlib
import json
import secrets
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_utils.address import to_checksum_address
from tillkeeper_signer.app import make_app, read_owners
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


def allowance(key: Ed25519PrivateKey = TOKEN_KEY, **changes: Any) -> str:
    fields = {
        "allowance_id": "all_1",
        "owner": "acme",
        "agent": "research-bot",
        "network": "eip155:84532",
        "asset": "0x036cbd53842c5426634e7929541ec2318f3dcf7e",
        "payees": ["0x" + "ab" * 20, "0x" + "cd" * 20],
        "per_payment": "12500",
        "total": "30000",
        "issued_at": NOW,
        "expires_at": NOW + 3600,
    }
    signed = f"al1.{b64(json.dumps(fields | changes).encode())}"
    return f"{signed}.{b64(key.sign(signed.encode()))}"


def changed(**changes: Any) -> Payment:
    return Payment(**{**vars(PAYMENT), **changes})


def order(**changes: Any) -> Payment:
    """Return a payment with a retry key of its own."""
    return changed(retry_key=secrets.token_hex(8), **changes)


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


def test_a_wallet_pays_only_for_its_own_owners(tmp_path: Path) -> None:
    """The core service signs tokens for all its owners, and any of them can approve any payee."""
    with closing(UsedTokens(tmp_path / "tokens.db")) as used:
        signer = Signer(
            WALLET, TOKEN_KEY.public_key(), used, owners={"acme"}, clock=lambda: NOW + 1
        )
        with pytest.raises(Refused, match="wrong_owner"):
            signer.sign(token(owner="somebody-else"), PAYMENT)
        with pytest.raises(Refused, match="wrong_owner"):
            signer.sign_from_allowance(allowance(owner="somebody-else"), order())
        with pytest.raises(Refused, match="wrong_owner"):
            signer.look_up("somebody-else", "tok_1")
        assert signer.sign(token(), PAYMENT)
        assert signer.sign_from_allowance(allowance(), order())


@pytest.mark.parametrize(
    ("text", "owners"), [("acme", {"acme"}), (" acme, beta ,", {"acme", "beta"}), ("*", None)]
)
def test_the_owners_of_a_wallet(text: str, owners: set[str] | None) -> None:
    assert read_owners(text) == owners


@pytest.mark.parametrize("text", ["", " , ", "acme,*"])
def test_the_owners_of_a_wallet_must_be_clear(text: str) -> None:
    with pytest.raises(SystemExit, match="SIGNER_OWNERS"):
        read_owners(text)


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
    assert signer.look_up("acme", "tok_1")["used"] is False
    with pytest.raises(Refused, match="token_used"):
        signer.sign(token(), PAYMENT)


def test_a_used_token_can_be_looked_up(signer: Signer) -> None:
    signed = signer.sign(token(), PAYMENT)["authorization"]
    found = signer.look_up("acme", "tok_1")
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
    with pytest.raises(Refused, match="not_in_allowance"):
        signer.sign_from_allowance(allowance(), order(amount=amount))


def test_an_allowance_signs_until_the_total_is_used_up(signer: Signer) -> None:
    for payee in ("0x" + "ab" * 20, "0x" + "CD" * 20):
        message = signer.sign_from_allowance(allowance(), order(payee=payee))["authorization"]
        assert (message["to"], message["value"]) == (to_checksum_address(payee), "12500")
    for again in (allowance(), allowance(allowance_id="all_2"), allowance(agent="other")):
        with pytest.raises(Refused, match="allowance_used_up"):
            signer.sign_from_allowance(again, order())
    signer.sign_from_allowance(allowance(), order(amount="5000"))
    assert signer.sign_from_allowance(allowance(owner="other"), order())


def test_one_retry_key_pays_once(signer: Signer) -> None:
    """Also if Tillkeeper went down, or came back, between two tries."""
    one, two = changed(retry_key="one"), changed(retry_key="two")
    signer.sign_from_allowance(allowance(), one)
    signer.sign(token(), two)
    with pytest.raises(Refused, match="token_used"):
        signer.sign_from_allowance(allowance(), one)
    with pytest.raises(Refused, match="token_used"):
        signer.sign_from_allowance(allowance(), two)
    with pytest.raises(Refused, match="token_used"):
        signer.sign(token(token_id="tok_2"), one)  # noqa: S106 - made up
    assert signer.look_up("acme", "tok_2")["used"] is False
    assert len(signer.tell(0)) == 1, "a refused payment is not counted"
    signer.sign(token(token_id="tok_3", agent="other"), one)  # noqa: S106 - made up


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": "12501"},
        {"payee": "0x" + "ef" * 20},
        {"network": "eip155:8453"},
        {"asset": "0x" + "12" * 20},
    ],
)
def test_an_allowance_covers_only_what_it_says(signer: Signer, changes: dict[str, str]) -> None:
    with pytest.raises(Refused, match="not_in_allowance"):
        signer.sign_from_allowance(allowance(), order(**changes))
    assert signer.tell(0) == []


@pytest.mark.parametrize(
    ("text", "code"),
    [
        (allowance(Ed25519PrivateKey.generate()), "token_invalid"),
        (allowance(total=30000), "token_invalid"),
        (allowance(payees="0x" + "ab" * 20), "token_invalid"),
        (allowance(payees=[1]), "token_invalid"),
        (allowance(extra="1"), "token_invalid"),
        (token(), "token_invalid"),
        (allowance(expires_at=NOW + 1), "token_expired"),
        (allowance(issued_at=NOW + 5), "token_expired"),
    ],
)
def test_a_wrong_or_old_allowance_is_refused(signer: Signer, text: str, code: str) -> None:
    with pytest.raises(Refused, match=code):
        signer.sign_from_allowance(text, order())


def test_a_token_and_an_allowance_cannot_stand_in_for_each_other(signer: Signer) -> None:
    with pytest.raises(Refused, match="token_invalid"):
        signer.sign(allowance(), PAYMENT)


def test_many_requests_at_once_cannot_spend_more_than_the_allowance(signer: Signer) -> None:
    results: list[str] = []

    def pay() -> None:
        try:
            signer.sign_from_allowance(allowance(total="100000"), order())
            results.append("signed")
        except Refused as error:
            results.append(str(error))

    threads = [threading.Thread(target=pay) for _ in range(30)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert (results.count("signed"), results.count("allowance_used_up")) == (8, 22)


def test_the_allowance_is_free_again_after_a_day_and_survives_a_restart(tmp_path: Path) -> None:
    def pay(at: int) -> None:
        with closing(UsedTokens(tmp_path / "t.db")) as used:
            signer = Signer(WALLET, TOKEN_KEY.public_key(), used, clock=lambda: at)
            text = allowance(total="12500", issued_at=at - 1, expires_at=at + 10)
            signer.sign_from_allowance(text, order())

    pay(NOW)
    with pytest.raises(Refused, match="allowance_used_up"):
        pay(NOW + 86_399)
    pay(NOW + 86_400)


def test_the_core_service_hears_about_payments_from_an_allowance(signer: Signer) -> None:
    signed = signer.sign_from_allowance(allowance(), order())["authorization"]
    signer.sign_from_allowance(allowance(), order(amount="7"))
    first, second = signer.tell(0)
    assert (first["payee"], first["amount"], first["at"]) == ("0x" + "ab" * 20, "12500", NOW + 1)
    assert first["token_id"] == f"tok_{signed['nonce'][2:26]}", "the agent can work it out"
    assert "seller.example" not in str(first), "only a fingerprint of the address is kept"
    assert signer.tell(0) == [first, second], "it tells again until we say that it is recorded"
    assert signer.tell(first["number"]) == [second]
    assert signer.tell(0) == [second]
    found = signer.look_up("acme", first["token_id"])
    assert (found["used"], found["nonce"]) == (True, signed["nonce"])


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
        (b"[" * 16_000, 422),
        (b'{"token": ' + b"9" * 6_000 + b"}", 422),
        (json.dumps({"payment": vars(PAYMENT)}).encode(), 422),
        (json.dumps({"token": token()}).encode(), 422),
        (json.dumps({"token": None, "payment": vars(PAYMENT)}).encode(), 422),
        (json.dumps({"token": "", "payment": vars(PAYMENT)}).encode(), 403),
        (json.dumps({"token": token(), "payment": vars(PAYMENT) | {"x": 1}}).encode(), 422),
        (json.dumps({"token": token(), "payment": vars(PAYMENT) | {"amount": 1}}).encode(), 422),
        (json.dumps({"token": token(), "payment": vars(PAYMENT)}).encode(), 200),
        (json.dumps({"allowance": allowance(), "payment": vars(order())}).encode(), 200),
        (json.dumps({"allowance": allowance(), "payment": vars(PAYMENT)}).encode(), 422),
        (json.dumps({"other": allowance(), "payment": vars(PAYMENT)}).encode(), 422),
        (
            json.dumps(
                {"allowance": allowance(), "token": token(), "payment": vars(PAYMENT)}
            ).encode(),
            422,
        ),
    ],
)
async def test_the_api_reads_requests_strictly(signer: Signer, body: bytes, code: int) -> None:
    transport = httpx.ASGITransport(app=make_app(signer, "core"))
    async with httpx.AsyncClient(transport=transport, base_url="http://signer") as http:
        assert (await http.post("/sign", content=body)).status_code == code


@pytest.mark.anyio
async def test_a_failure_says_nothing_about_the_request(
    signer: Signer, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(text: str, _: Payment) -> None:
        raise RuntimeError(text)

    monkeypatch.setattr(signer, "sign", broken)
    transport = httpx.ASGITransport(app=make_app(signer, "core"))
    async with httpx.AsyncClient(transport=transport, base_url="http://signer") as http:
        sent = {"token": "tk1.secret", "payment": vars(PAYMENT)}
        reply = await http.post("/sign", json=sent)
    assert (reply.status_code, reply.json()["error"]["code"]) == (500, "internal_error")
    assert "RuntimeError" in caplog.text
    assert "in broken" in caplog.text
    assert "tk1.secret" not in reply.text + caplog.text


@pytest.mark.anyio
async def test_an_endless_request_is_refused(signer: Signer) -> None:
    async def endless() -> AsyncIterator[bytes]:
        while True:
            yield b"x" * 1000

    transport = httpx.ASGITransport(app=make_app(signer, "core"))
    async with httpx.AsyncClient(transport=transport, base_url="http://signer") as http:
        assert (await http.post("/sign", content=endless())).status_code == 422


@pytest.mark.anyio
async def test_only_the_core_service_can_look_up_tokens(signer: Signer) -> None:
    transport = httpx.ASGITransport(app=make_app(signer, "core"))
    async with httpx.AsyncClient(transport=transport, base_url="http://signer") as http:
        assert (await http.post("/tokens/tok_1?owner=acme")).status_code == 401
        wrong = {"Authorization": "Bearer nope"}
        assert (await http.post("/tokens/tok_1?owner=acme", headers=wrong)).status_code == 401
        right = {"Authorization": "Bearer core"}
        assert (await http.post("/tokens/tok_1?owner=acme", headers=right)).json()["used"] is False
        assert (await http.post("/allowance-payments/0", headers=wrong)).status_code == 401
        assert (await http.post("/allowance-payments/0", headers=right)).json() == []
