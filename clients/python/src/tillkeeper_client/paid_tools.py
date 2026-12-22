"""Pays for MCP tools that ask for money, following the x402 rules for MCP.

A paid tool answers its first call with an error that holds the price. We ask Tillkeeper, pay if the
answer is yes, and send the same call again with the payment inside `_meta`.
Spec: https://github.com/x402-foundation/x402/blob/main/specs/transports-v2/mcp.md
"""

import json
from collections.abc import Awaitable, Callable, Iterator
from typing import Any
from urllib.parse import quote

import httpx
from pydantic import ValidationError
from x402.schemas import PaymentRequired

from tillkeeper_client.client import CannotPay, PaymentStopped, PriceTooOld, Tillkeeper

PAYMENT = "x402/payment"
RECEIPT = "x402/payment-response"

type Send = Callable[[bytes], Awaitable[httpx.Response]]


def read_call(body: bytes) -> dict[str, Any] | None:
    """Return the message if it calls a tool."""
    try:
        message = json.loads(body)
    except ValueError:
        return None
    if not isinstance(message, dict) or message.get("method") != "tools/call":
        return None
    params = message.get("params")
    named = isinstance(params, dict) and isinstance(params.get("name"), str)
    return message if named and "id" in message else None


def _messages(reply: httpx.Response) -> Iterator[Any]:
    """Read what the server sent: one JSON message, or a stream of events with one in each."""
    if not reply.headers.get("content-type", "").startswith("text/event-stream"):
        yield reply.json()
        return
    for event in reply.text.replace("\r\n", "\n").split("\n\n"):
        lines = [x[5:].removeprefix(" ") for x in event.split("\n") if x.startswith("data:")]
        if text := "\n".join(lines):
            yield json.loads(text)


def _result(reply: httpx.Response, call: dict[str, Any]) -> dict[str, Any] | None:
    """Find the result of our call."""
    try:
        for message in _messages(reply):
            if isinstance(message, dict) and message.get("id") == call["id"]:
                result = message.get("result")
                return result if isinstance(result, dict) else None
    except ValueError:
        pass
    return None


def _price(result: dict[str, Any] | None) -> PaymentRequired | None:
    """Return the seller's offers, if this result asks for money."""
    if not result or not result.get("isError"):
        return None
    asked = result.get("structuredContent")
    if not isinstance(asked, dict) or "x402Version" not in asked:
        try:
            asked = json.loads(result["content"][0]["text"])
        except (ValueError, KeyError, IndexError, TypeError):
            return None
    if not isinstance(asked, dict) or "x402Version" not in asked or "accepts" not in asked:
        return None
    if asked["x402Version"] != 2:
        raise CannotPay("This seller uses an old version of x402, which we do not support")
    try:
        return PaymentRequired.model_validate(asked)
    except ValidationError as error:
        raise CannotPay("We cannot read this seller's price") from error


def _outcome(result: dict[str, Any] | None) -> str:
    """Say how a paid call went. The seller says this, so it never frees any budget."""
    if result is None:
        return "not_delivered"
    receipt = (result.get("_meta") or {}).get(RECEIPT)
    if isinstance(receipt, dict) and receipt.get("success") is False:
        return "payment_failed"
    if result.get("isError"):
        return "payment_failed" if _asks_again(result) else "not_delivered"
    return "delivered"


def _asks_again(result: dict[str, Any]) -> bool:
    try:
        return _price(result) is not None
    except CannotPay:
        return True


async def pay_if_asked(
    keeper: Tillkeeper, address: str, call: dict[str, Any], reply: httpx.Response, send: Send
) -> httpx.Response:
    """Look at the first answer. If the tool asks for money, pay for it and call it again."""
    if not reply.is_success or (required := _price(_result(reply, call))) is None:
        return reply
    params = call["params"]
    tool = f"{address}#{quote(params['name'], safe='')}"
    try:
        payment, decision_id = await keeper.pay(required, tool, can_ask_again=True)
    except PriceTooOld as late:
        reply = await send(json.dumps(call).encode())
        if not reply.is_success or (required := _price(_result(reply, call))) is None:
            return reply
        payment, decision_id = await keeper.pay(required, tool, after=late)
    meta = {**(params.get("_meta") or {}), PAYMENT: payment}
    again = await send(json.dumps({**call, "params": {**params, "_meta": meta}}).encode())
    outcome = _outcome(_result(again, call)) if again.is_success else "not_delivered"
    await keeper.report_quietly(decision_id, outcome)
    return again


def explain(call: dict[str, Any], error: CannotPay) -> dict[str, Any]:
    """Tell the agent that nothing was paid, as the result of its tool call."""
    told: dict[str, Any] = {"paid": False, "message": str(error)}
    if isinstance(error, PaymentStopped):
        told["decision"] = dict(error.decision.data)
    content = [{"type": "text", "text": json.dumps(told)}]
    result = {"resultType": "complete", "isError": True, "content": content}
    return {"jsonrpc": "2.0", "id": call["id"], "result": result}
