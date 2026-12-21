"""A facilitator for the local test chain: it checks signed payments and puts them on the chain.

Public facilitators cannot see a chain on your machine, so we run our own. It pays the network fee
from a wallet that holds only made-up money.
"""

import os
from pathlib import Path
from typing import Any

import httpx
from eth_account import Account
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from x402 import x402FacilitatorSync
from x402.mechanisms.evm import FacilitatorWeb3Signer
from x402.mechanisms.evm.exact import register_exact_evm_facilitator
from x402.schemas import PaymentPayload, PaymentRequirements

from tillkeeper_demo.chain import NETWORK, give_fee_money


def make_app(key: str, node: str) -> FastAPI:
    """Build the three calls that x402 sellers need."""
    facilitator = x402FacilitatorSync()
    signer = FacilitatorWeb3Signer(private_key=key, rpc_url=node)
    register_exact_evm_facilitator(facilitator, signer, networks=NETWORK)
    app = FastAPI(title="Demo facilitator")

    async def read(request: Request) -> tuple[PaymentPayload, PaymentRequirements]:
        body = await request.json()
        return (
            PaymentPayload.model_validate(body["paymentPayload"]),
            PaymentRequirements.model_validate(body["paymentRequirements"]),
        )

    @app.get("/supported")
    def supported() -> Any:
        return facilitator.get_supported().model_dump(by_alias=True, exclude_none=True)

    @app.post("/verify")
    async def verify(request: Request) -> Any:
        result = await run_in_threadpool(facilitator.verify, *await read(request))
        return result.model_dump(by_alias=True, exclude_none=True)

    @app.post("/settle")
    async def settle(request: Request) -> Any:
        result = await run_in_threadpool(facilitator.settle, *await read(request))
        return result.model_dump(by_alias=True, exclude_none=True)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


def from_environment() -> FastAPI:
    """Build the facilitator from environment variables."""
    node = os.environ["DEMO_NODE"]
    key = Path(os.environ["DEMO_FACILITATOR_KEY_FILE"]).read_text().strip()
    with httpx.Client(timeout=10) as http:
        give_fee_money(http, node, Account.from_key(key).address)
    return make_app(key, node)
