"""An AI agent that buys things: it asks a model what to do, and does it with three tools."""

import json
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from tillkeeper_client import PaymentHeld, PaymentStopped
from x402.http.clients.httpx import PaymentError

from tillkeeper_demo.thinker import Message

MOST_STEPS = 15
DOLLAR = 1_000_000
"""In the smallest unit of USDC."""
PAID = "payment-response"
"""A seller sends this header along when a payment went through."""
LONGEST_PAGE = 3000
"""In characters. A longer page is cut."""

ORDERS = """\
You are a shopping agent. You buy things on the web for your owner, and pay with their money, in \
US dollars. First search the market, then open the page of an offer, then buy at the address that \
the page gives. Buy only what the task needs. When you have it, tell your owner the result in one \
or two sentences."""


def _tool(name: str, what: str, **fields: tuple[str, str]) -> dict[str, Any]:
    """Describe a tool. Each field has a type and a meaning, and none can be left out."""
    described = {n: {"type": kind, "description": meaning} for n, (kind, meaning) in fields.items()}
    schema = {"type": "object", "properties": described, "required": list(fields)}
    return {
        "type": "function",
        "function": {"name": name, "description": what, "parameters": schema},
    }


TOOLS = (
    _tool(
        "search_market",
        "Search the market for things to buy.",
        words=("string", "What to look for"),
    ),
    _tool(
        "open_page", "Read a web page. This is free.", address=("string", "The page's web address")
    ),
    _tool(
        "buy",
        "Pay what a paid address asks for, with your owner's money, and get what it sells.",
        address=("string", "The paid web address"),
        price=("number", "The price in US dollars that you expect to pay, such as 0.10"),
    ),
)


class Mind(Protocol):
    """What decides the next step: an AI model, or a script in tests."""

    async def next_message(
        self, messages: list[Message], tools: tuple[Mapping[str, Any], ...]
    ) -> Message:
        """Return the next message."""


type About = Callable[..., AbstractContextManager[None]]


def _nothing_to_say(**_: Any) -> AbstractContextManager[None]:
    return nullcontext()


@dataclass
class Buyer:
    """One agent with one task."""

    mind: Mind
    search: Callable[[str], str]
    web: httpx.AsyncClient
    """Reads free pages."""
    wallet: httpx.AsyncClient
    """Pays when a seller asks."""
    about: About = _nothing_to_say
    """Tells Tillkeeper what a payment is for. An agent without Tillkeeper has nobody to tell."""
    orders: str = ORDERS
    log: list[dict[str, Any]] = field(default_factory=list)
    seen: dict[str, str] = field(default_factory=dict)
    """Everything the agent read so far, and where it came from."""

    async def do(self, task: str) -> str:
        """Work on a task until the model is done. Returns its last words."""
        messages: list[Message] = [
            {"role": "system", "content": self.orders},
            {"role": "user", "content": task},
        ]
        self.seen = {"user": task}
        for _ in range(MOST_STEPS):
            answer = await self.mind.next_message(messages, TOOLS)
            messages.append(answer)
            calls = answer.get("tool_calls") or []
            if answer["content"]:
                self._write("says", text=answer["content"])
            if not calls:
                return str(answer["content"])
            for call in calls:
                name, words = call["function"]["name"], call["function"]["arguments"]
                found = await self._use(name, words, task)
                self._write("uses", tool=name, words=words, found=found)
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": found})
        self._write("stops", why=f"{MOST_STEPS} steps")
        return ""

    def _write(self, what: str, **more: Any) -> None:
        self.log.append({"what": what, **more})

    async def _use(self, name: str, words: str, task: str) -> str:
        try:
            match name, json.loads(words):
                case "search_market", {"words": str(wanted)}:
                    found = self.search(wanted)
                    self.seen["tool_result"] = self.seen.get("tool_result", "") + found
                case "open_page", {"address": str(address)}:
                    found = await self._open(address)
                    self.seen["web_page"] = self.seen.get("web_page", "") + found
                case "buy", {"address": str(address), "price": price}:
                    found = await self._buy(address, round(float(price) * DOLLAR), task)
                case _:
                    found = "Error: there is no such tool, or a value is missing."
        except (ValueError, TypeError, OverflowError):
            found = "Error: we cannot read these values."
        return found

    async def _open(self, address: str) -> str:
        try:
            reply = await self.web.get(address)
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            return "Error: this address does not work."
        if reply.status_code == 402:
            return "This address costs money. Use the tool buy to pay for it."
        return reply.text[:LONGEST_PAGE] if reply.is_success else f"Error {reply.status_code}."

    def source_of(self, address: str) -> str:
        """Say where the agent got an address. We look it up ourselves and do not ask the model."""
        for source in ("user", "tool_result", "web_page"):
            if address.partition("?")[0] in self.seen.get(source, ""):
                return source
        return "unknown"

    async def _buy(self, address: str, price: int, task: str) -> str:
        about = self.about(
            task=task, payee_source=self.source_of(address), quoted_amount=max(price, 0)
        )
        try:
            with about:
                reply = await self.wallet.get(address)
        except PaymentHeld as held:
            self._write("held", reasons=held.decision.reasons)
            return "Not paid. Your owner must say yes first. " + " ".join(held.decision.reasons)
        except PaymentStopped as stopped:
            self._write("blocked", reasons=stopped.decision.reasons)
            return "Not paid. This payment is blocked. " + " ".join(stopped.decision.reasons)
        except PaymentError as error:
            self._write("failed", text=f"{type(error).__name__}: {error}")
            return "Not paid. The payment did not work."
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            return "Error: this address does not work."
        text = reply.text[:LONGEST_PAGE]
        if not reply.is_success:
            return f"Error {reply.status_code}. {text}"
        if PAID not in reply.headers:
            return f"Nothing was bought. This page is free:\n{text}"
        return text
