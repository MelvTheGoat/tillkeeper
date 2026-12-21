"""Ask the public Base Sepolia facilitator if it accepts a payment signed by our signer.

Nothing is paid. The script asks for `/verify` only, which checks a signed payment and does not send
it. The test wallet is made for this run and is empty, so the right answer is "insufficient funds":
the format and the signature are fine, and only the money is missing.
"""

import hashlib
import json
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from eth_account import Account
from stack import USDC
from tillkeeper_signer.signer import Payment, Signer, UsedTokens

from tillkeeper.contracts import ApprovalToken, issue_token

FACILITATOR = "https://x402.org/facilitator"
SELLER = "https://seller.example/report"


def main() -> None:
    """Sign one payment and ask."""
    key, wallet, seller = Ed25519PrivateKey.generate(), Account.create(), Account.create().address
    now = int(time.time())
    token = ApprovalToken(
        token_id="tok_try",  # noqa: S106 - an ID, not a secret
        decision_id="dec_try",
        owner="try",
        agent="try",
        network="eip155:84532",
        asset=USDC.lower(),
        payee=seller.lower(),
        amount=1000,
        resource_hash=hashlib.sha256(SELLER.encode()).hexdigest(),
        issued_at=now,
        expires_at=now + 60,
    )
    payment = Payment("eip155:84532", USDC, seller, "1000", SELLER, 60)
    with tempfile.TemporaryDirectory() as folder, closing(UsedTokens(Path(folder) / "t")) as used:
        signed = Signer(wallet, key.public_key(), used).sign(issue_token(token, key), payment)
    offer = {
        "scheme": "exact",
        "network": payment.network,
        "asset": USDC,
        "amount": payment.amount,
        "payTo": seller,
        "maxTimeoutSeconds": 60,
        "extra": {"name": "USDC", "version": "2"},
    }
    broken = signed | {"signature": "0x" + "11" * 64 + "1b"}
    for name, payload in {"our payment": signed, "a broken signature": broken}.items():
        body = {
            "x402Version": 2,
            "paymentPayload": {
                "x402Version": 2,
                "resource": {"url": SELLER},
                "accepted": offer,
                "payload": payload,
            },
            "paymentRequirements": offer,
        }
        reply = httpx.post(f"{FACILITATOR}/verify", json=body, timeout=30)
        try:
            answer = reply.json()
        except json.JSONDecodeError:
            sys.exit(f"status {reply.status_code}, and no answer we can read")
        print(f"{name}: valid={answer.get('isValid')}, reason={answer.get('invalidReason')}")


if __name__ == "__main__":
    main()
