"""The part that asks an AI model, with a made-up server in place of the model."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest
from tillkeeper_demo.thinker import LimitReached, Thinker

pytestmark = pytest.mark.anyio
ASK = [{"role": "user", "content": "Buy the tide table."}]
CALL = {"name": "buy", "arguments": '{"address": "http://a.example"}'}
ANSWER: dict[str, Any] = {
    "choices": [
        {
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{"id": "random-81", "type": "function", "function": CALL}],
            }
        }
    ],
    "usage": {"total_tokens": 60},
}


class Server:
    """Always answers the same."""

    def __init__(self, code: int) -> None:
        self.code, self.answer, self.asked = code, ANSWER, list[Mapping[str, Any]]()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(json.loads(request.content))
        return httpx.Response(self.code, json=self.answer)

    def thinker(self, folder: Path | None = None, limit: int = 1000) -> Thinker:
        http = httpx.AsyncClient(transport=httpx.MockTransport(self))
        return Thinker(http, "http://model/v1", "some-model", folder, limit)


async def test_an_answer_is_kept_without_random_names(tmp_path: Path) -> None:
    server = Server(200)
    thinker = server.thinker(tmp_path)
    first = await thinker.next_message(ASK, [])
    assert first["tool_calls"] == [{"id": "call_0", "type": "function", "function": CALL}]
    assert first["content"] == ""
    assert await server.thinker(tmp_path).next_message(ASK, []) == first
    assert len(server.asked) == 1, "the second time costs nothing"
    await thinker.next_message([*ASK, first], [])
    assert len(server.asked) == 2


@pytest.mark.parametrize("words", ['{"address": "http://a.example\\n', "[1]", "", "7"])
async def test_a_broken_tool_call_loses_its_arguments(tmp_path: Path, words: str) -> None:
    server = Server(200)
    server.answer = json.loads(json.dumps(ANSWER))
    server.answer["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = words
    for _ in range(2):
        message = await server.thinker(tmp_path).next_message(ASK, [])
        assert message["tool_calls"][0]["function"] == {"name": "buy", "arguments": "{}"}


async def test_a_refusal_is_an_error() -> None:
    server = Server(401)
    with pytest.raises(httpx.HTTPStatusError):
        await server.thinker().next_message(ASK, [])
    assert len(server.asked) == 1


async def test_it_stops_at_the_limit_of_the_owner() -> None:
    server = Server(200)
    thinker = server.thinker(limit=100)
    await thinker.next_message(ASK, [])
    await thinker.next_message(ASK, [])
    with pytest.raises(LimitReached):
        await thinker.next_message(ASK, [])
    assert len(server.asked) == 2


def test_it_names_the_settings_that_are_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_MODEL_URL", raising=False)
    monkeypatch.setenv("AGENT_MODEL_NAME", "some-model")
    with pytest.raises(SystemExit, match=r"AGENT_MODEL_URL$"):
        Thinker.from_environment()
