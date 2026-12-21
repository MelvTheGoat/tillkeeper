"""An honest demo seller that takes x402 payments in test USDC."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp
from starlette.routing import Route
from x402 import x402ResourceServer
from x402.http import FacilitatorConfig, HTTPFacilitatorClient, PaymentOption, RouteConfig
from x402.http.middleware.fastapi import payment_middleware
from x402.mechanisms.evm.exact import register_exact_evm_server

from tillkeeper_demo.chain import NETWORK
from tillkeeper_demo.tools import make_tools


@dataclass(frozen=True)
class Product:
    """Something the shop sells."""

    price: str
    description: str
    content: str


PRODUCTS = {
    "weather": Product("$0.001", "The weather in Lisbon today", "Sunny, 17 degrees."),
    "report": Product("$0.05", "A short market report", "Demo prices went up and down."),
    "photo": Product("$0.20", "One photo with a licence", "Imagine a photo of a boat."),
    "dataset": Product("$0.80", "A year of demo sales data", "month,sales\n1,10\n2,12\n"),
    "archive": Product("$25.00", "Every demo report since 2020", "It is a very long read."),
}


def make_app(pay_to: str, facilitator_url: str) -> FastAPI:
    """Build the shop."""
    server = x402ResourceServer(HTTPFacilitatorClient(FacilitatorConfig(url=facilitator_url)))
    register_exact_evm_server(server, NETWORK)
    tools = make_tools(server, pay_to)

    @asynccontextmanager
    async def run(_: FastAPI) -> AsyncIterator[None]:
        async with tools.run():
            yield

    app = FastAPI(title="Demo shop", lifespan=run)
    app.router.routes.append(Route("/mcp", StreamableHTTPASGIApp(tools)))
    routes = {
        f"GET /{name}": RouteConfig(
            accepts=PaymentOption(
                scheme="exact",
                pay_to=pay_to,
                price=product.price,
                network=NETWORK,
                max_timeout_seconds=60,
            ),
            description=product.description,
            mime_type="application/json",
        )
        for name, product in PRODUCTS.items()
    }
    app.middleware("http")(payment_middleware(routes, server))

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/")
    def prices() -> dict[str, dict[str, str]]:
        return {n: {"price": p.price, "what": p.description} for n, p in PRODUCTS.items()}

    @app.get("/{name}")
    def product(name: str) -> dict[str, str]:
        return {"product": name, "content": PRODUCTS[name].content}

    return app


def from_environment() -> FastAPI:
    """Build the shop from environment variables."""
    wallet = Path(os.environ["DEMO_SHOP_WALLET_FILE"]).read_text().strip()
    return make_app(wallet, os.environ["DEMO_FACILITATOR_URL"])
