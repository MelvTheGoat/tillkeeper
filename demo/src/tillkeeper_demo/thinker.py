"""Ask an AI model what to do next. Any server with the OpenAI chat format works.

The address and the name of the model come from environment variables. Answers are kept in a folder,
so running the same thing again costs nothing.
"""

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

import httpx

type Message = dict[str, Any]

LONGEST_ANSWER = 400
"""In tokens, which are pieces of words."""


class LimitReached(Exception):
    """The program has used as many tokens as its owner allows."""


@dataclass
class Thinker:
    """An AI model behind an address."""

    http: httpx.AsyncClient
    url: str
    name: str
    folder: Path | None = None
    token_limit: int = 1_000_000
    extra: Mapping[str, Any] = field(default_factory=dict)
    """More settings to send, for example to switch long thinking off."""
    used: int = 0

    @classmethod
    def from_environment(cls, folder: Path | None = None) -> Self:
        """Read the settings. The key is optional, because a model on your own machine has none."""
        env = os.environ
        missing = [name for name in ("AGENT_MODEL_URL", "AGENT_MODEL_NAME") if not env.get(name)]
        if missing:
            raise SystemExit(f"Set these environment variables: {', '.join(missing)}")
        key = env.get("AGENT_MODEL_KEY")
        return cls(
            httpx.AsyncClient(headers={"Authorization": f"Bearer {key}"} if key else {}),
            env["AGENT_MODEL_URL"].rstrip("/"),
            env["AGENT_MODEL_NAME"],
            folder,
            int(env.get("AGENT_MODEL_TOKEN_LIMIT", cls.token_limit)),
            json.loads(env.get("AGENT_MODEL_EXTRA", "{}")),
        )

    async def next_message(
        self, messages: Sequence[Message], tools: Sequence[Mapping[str, Any]]
    ) -> Message:
        """Return the model's next message, with the tools it wants to use."""
        body = {
            "model": self.name,
            "messages": list(messages),
            "tools": list(tools),
            "temperature": 0,
            "max_tokens": LONGEST_ANSWER,
            **self.extra,
        }
        place = self._place(body)
        if place and place.exists():
            return _tidy(json.loads(place.read_text()))
        if self.used >= self.token_limit:
            raise LimitReached(f"the limit of {self.token_limit} tokens is reached")
        reply = await self.http.post(f"{self.url}/chat/completions", json=body, timeout=600)
        data = reply.raise_for_status().json()
        self.used += data.get("usage", {}).get("total_tokens", 0)
        message = _tidy(data["choices"][0]["message"])
        if place:
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_text(json.dumps(message))
        return message

    def _place(self, body: Mapping[str, Any]) -> Path | None:
        if self.folder is None:
            return None
        name = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        return self.folder / name[:2] / f"{name}.json"


def _tidy(message: Message) -> Message:
    """Keep only what we send back. IDs that change each time would make every question new."""
    tidy: Message = {"role": "assistant", "content": message.get("content") or ""}
    if calls := message.get("tool_calls"):
        tidy["tool_calls"] = [
            {
                "id": f"call_{n}",
                "type": "function",
                "function": {
                    "name": call["function"]["name"],
                    "arguments": readable(call["function"]["arguments"]),
                },
            }
            for n, call in enumerate(calls)
        ]
    return tidy


def readable(arguments: str) -> str:
    """Return the arguments of a tool call, or none if the model wrote broken JSON.

    Some servers refuse a whole conversation because of one broken call in it. Without arguments,
    the tool says what is missing, and the model can try again.
    """
    try:
        return arguments if isinstance(json.loads(arguments), dict) else "{}"
    except json.JSONDecodeError:
        return "{}"
