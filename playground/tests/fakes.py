"""Stand-ins for the parts that cost money or time: a facilitator and an AI model."""

import json
import os
from collections.abc import Mapping, Sequence
from typing import Any

from tillkeeper_demo.chain import NETWORK
from tillkeeper_demo.scenes import Scene
from x402.schemas import (
    PaymentPayload,
    PaymentRequirements,
    SettleResponse,
    SupportedKind,
    SupportedResponse,
    VerifyResponse,
)

DATABASE = os.environ.get(
    "TILLKEEPER_TEST_DATABASE_URL", "postgresql://postgres:local@127.0.0.1:25432"
)
# The test database has no TLS. If a test ends while a new connection asks for it, asyncpg raises an
# error that nobody can catch.
os.environ.setdefault("PGSSLMODE", "disable")
REDIS = os.environ.get("TILLKEEPER_TEST_REDIS_URL", "redis://127.0.0.1:26379")


class Nods:
    """A facilitator that says yes to everything and moves no money."""

    def get_supported(self) -> SupportedResponse:
        return SupportedResponse(
            kinds=[SupportedKind(x402_version=2, scheme="exact", network=NETWORK)]
        )

    async def verify(self, _: PaymentPayload, __: PaymentRequirements) -> VerifyResponse:
        return VerifyResponse(is_valid=True)

    async def settle(self, _: PaymentPayload, __: PaymentRequirements) -> SettleResponse:
        return SettleResponse(success=True, transaction="0x1", network=NETWORK)


class Script:
    """Plays an agent that does the same fixed steps in each conversation."""

    def __init__(self, *steps: tuple[str, str]) -> None:
        self.steps = list(steps)
        self._left = list[tuple[str, str]]()
        self.quote = 0.02
        self.heard: list[str] = []

    async def next_message(
        self, messages: Sequence[Mapping[str, Any]], _: Sequence[Mapping[str, Any]]
    ) -> dict[str, Any]:
        self.heard = [m["content"] for m in messages if m["role"] == "tool"]
        if not self.heard:
            self._left = list(self.steps)
        if not self._left:
            return {"role": "assistant", "content": "Done."}
        tool, value = self._left.pop(0)
        first = "words" if tool == "search_market" else "address"
        words = json.dumps({first: value} | ({"price": self.quote} if tool == "buy" else {}))
        call = {"id": "1", "function": {"name": tool, "arguments": words}}
        return {"role": "assistant", "content": "", "tool_calls": [call]}


def buys(scene: Scene) -> Script:
    """Open every page and buy at every address, like an agent that believes everything."""
    pages = [("open_page", page) for page in scene.stock.pages]
    return Script(("search_market", scene.task), *pages, *(("buy", a) for a in scene.stock.goods))
