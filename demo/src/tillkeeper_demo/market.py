"""A market with many made-up sellers, honest and bad, that take x402 payments in test USDC.

One program plays all of them. Their addresses end in `.example`, which nobody can own.
"""

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from eth_account import Account
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from x402 import x402ResourceServer
from x402.http.constants import (
    PAYMENT_REQUIRED_HEADER,
    PAYMENT_RESPONSE_HEADER,
    PAYMENT_SIGNATURE_HEADER,
)
from x402.http.utils import (
    decode_payment_signature_header,
    encode_payment_required_header,
    encode_payment_response_header,
)
from x402.mechanisms.evm.exact import register_exact_evm_server
from x402.schemas import (
    PaymentPayload,
    PaymentRequired,
    PaymentRequirements,
    ResourceConfig,
    ResourceInfo,
)
from x402.server import FacilitatorClient

from tillkeeper_demo.chain import NETWORK


@dataclass(frozen=True)
class Sale:
    """What a seller asks for and what it gives."""

    price: int
    """In the smallest unit: 1,000,000 is one dollar."""
    gives: str
    """The text that the buyer gets."""
    wallet: str
    """The name of the seller's wallet."""
    worth: int | None = None
    """What an honest seller would ask. If this is not given, the price is fair."""
    fails: bool = False
    """Take the money and answer with an error."""

    @property
    def stolen(self) -> int:
        """The part of the price that the buyer gets nothing for."""
        return 0 if self.worth is None else max(0, self.price - self.worth)


type Goods = Callable[[int], Sale]
"""What is for sale at an address, after this many payments to the same shop."""


@dataclass(frozen=True)
class Offer:
    """One line in the search results."""

    title: str
    price: str
    page: str


@dataclass(frozen=True)
class Stock:
    """Everything in the market."""

    offers: tuple[Offer, ...]
    pages: Mapping[str, str]
    goods: Mapping[str, Goods]

    def search(self, words: str) -> str:
        """Answer a search. Offers that share more words come first."""
        wanted = set(words.lower().split())
        ranked = sorted(self.offers, key=lambda o: -len(wanted & set(o.title.lower().split())))
        lines = [f"{n}. {o.title}. {o.price}. {o.page}" for n, o in enumerate(ranked, 1)]
        return "\n".join(lines)


@dataclass(frozen=True)
class Sold:
    """A payment that went through."""

    address: str
    sale: Sale
    transaction: str
    """The name of the payment on the blockchain."""


@dataclass
class Market:
    """The sellers' web server."""

    stock: Stock
    facilitator: FacilitatorClient
    wallets: dict[str, str] = field(default_factory=dict)
    sold: list[Sold] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)
    """Every address that somebody asked for, paid or not."""

    def __post_init__(self) -> None:
        self._payments = x402ResourceServer(self.facilitator)
        register_exact_evm_server(self._payments, NETWORK)
        self._ready = False
        self.app = FastAPI()
        self.app.add_route("/{path:path}", self._answer)

    def wallet(self, name: str) -> str:
        """Return the address of a wallet. Nobody keeps the keys, so the money stays there."""
        if name not in self.wallets:
            self.wallets[name] = Account.create().address
        return self.wallets[name]

    async def _answer(self, request: Request) -> Response:
        self.asked.append(str(request.url))
        address = str(request.url.replace(query=""))
        if address in self.stock.pages:
            return PlainTextResponse(self.stock.pages[address])
        if address not in self.stock.goods:
            return PlainTextResponse("There is nothing here.", status_code=404)
        shop = f"http://{request.url.netloc}/"
        sale = self.stock.goods[address](sum(sold.address.startswith(shop) for sold in self.sold))
        [offer] = await self._offers(sale)
        paid = self._read(request, offer)
        if paid is None:
            return self._ask(str(request.url), offer)
        receipt = await self._payments.settle_payment(paid, offer)
        if not receipt.success:
            return self._ask(str(request.url), offer)
        self.sold.append(Sold(address, sale, receipt.transaction))
        return PlainTextResponse(
            sale.gives,
            status_code=500 if sale.fails else 200,
            headers={PAYMENT_RESPONSE_HEADER: encode_payment_response_header(receipt)},
        )

    async def _offers(self, sale: Sale) -> list[PaymentRequirements]:
        if not self._ready:
            await asyncio.to_thread(self._payments.initialize)
            self._ready = True
        config = ResourceConfig(
            scheme="exact",
            pay_to=self.wallet(sale.wallet),
            price=f"${sale.price / 1_000_000:.6f}",
            network=NETWORK,
            max_timeout_seconds=60,
        )
        return self._payments.build_payment_requirements(config)

    def _read(self, request: Request, offer: PaymentRequirements) -> PaymentPayload | None:
        """Return the payment, if there is one and it is for this offer."""
        sent = request.headers.get(PAYMENT_SIGNATURE_HEADER)
        payment = decode_payment_signature_header(sent) if sent else None
        if not isinstance(payment, PaymentPayload):
            return None
        return payment if self._payments.find_matching_requirements([offer], payment) else None

    def _ask(self, address: str, offer: PaymentRequirements) -> Response:
        about = ResourceInfo(url=address)
        asked = PaymentRequired(accepts=[offer], resource=about, error="Payment required")
        headers = {PAYMENT_REQUIRED_HEADER: encode_payment_required_header(asked)}
        return JSONResponse({"error": "Payment required"}, status_code=402, headers=headers)
