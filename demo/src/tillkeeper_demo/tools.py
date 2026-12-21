"""A paid MCP tool, following the x402 rules for MCP. The `x402` package has no part for this."""

import asyncio
import json
from typing import Any

from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp_types import (
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
    TextContent,
    Tool,
)
from pydantic import ValidationError
from x402 import x402ResourceServer
from x402.schemas import PaymentPayload, PaymentRequirements, ResourceConfig, ResourceInfo

from tillkeeper_demo.chain import NETWORK

PRICES = {"tide_table": ("$0.002", "The tides in Lisbon today", "High water at 04:10 and 16:35.")}


def make_tools(
    payments: x402ResourceServer, pay_to: str, prices: dict[str, tuple[str, str, str]] = PRICES
) -> StreamableHTTPSessionManager:
    """Build an MCP server where every tool costs money."""

    async def ask_for_money(
        name: str, offers: list[PaymentRequirements], why: str
    ) -> CallToolResult:
        about = ResourceInfo(url=f"mcp://tool/{name}", description=prices[name][1])
        asked = await payments.create_payment_required_response(offers, about, why)
        data = asked.model_dump(mode="json", by_alias=True, exclude_none=True)
        text = TextContent(type="text", text=json.dumps(data))
        return CallToolResult(content=[text], structured_content=data, is_error=True)

    async def list_tools(_: Any, __: PaginatedRequestParams | None) -> ListToolsResult:
        nothing: dict[str, Any] = {"type": "object", "properties": {}}
        return ListToolsResult(
            tools=[
                Tool(name=name, description=f"{what}. Costs {price}.", input_schema=nothing)
                for name, (price, what, _) in prices.items()
            ]
        )

    async def call_tool(context: Any, params: CallToolRequestParams) -> CallToolResult:
        name = params.name
        config = ResourceConfig(
            scheme="exact",
            pay_to=pay_to,
            price=prices[name][0],
            network=NETWORK,
            max_timeout_seconds=60,
        )
        try:
            offers = payments.build_payment_requirements(config)
        except RuntimeError:  # The first call asks the facilitator what it can do.
            await asyncio.to_thread(payments.initialize)
            offers = payments.build_payment_requirements(config)
        try:
            payment = PaymentPayload.model_validate((context.meta or {}).get("x402/payment"))
        except ValidationError:
            return await ask_for_money(name, offers, "Payment required")
        offer = payments.find_matching_requirements(offers, payment)
        if offer is None or not (await payments.verify_payment(payment, offer)).is_valid:
            return await ask_for_money(name, offers, "The payment is not valid")
        settled = await payments.settle_payment(payment, offer)
        if not settled.success:
            return await ask_for_money(name, offers, "The payment did not go through")
        receipt = settled.model_dump(mode="json", by_alias=True, exclude_none=True)
        return CallToolResult(
            content=[TextContent(type="text", text=prices[name][2])],
            _meta={"x402/payment-response": receipt},
        )

    server: Server[Any] = Server("demo-shop", on_list_tools=list_tools, on_call_tool=call_tool)
    return StreamableHTTPSessionManager(server, json_response=True, stateless=True)
