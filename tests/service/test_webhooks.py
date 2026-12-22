"""Messages to the owner's systems: signed, sent at least once, and never to a private address."""

import json
import socket
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import httpx
import pytest
from standardwebhooks import Webhook as Library

from tests.service.conftest import AGENT, PERSON, Api, TimeMachine
from tillkeeper.contracts import ErrorCode, PaymentRequest, TillkeeperError
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.webhooks import (
    MOST_WEBHOOKS,
    WAITS,
    NewWebhook,
    NotSent,
    Webhooks,
    find_address,
)

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]
KEY = b"k" * 32
URL = "https://owner.example/hooks"


class Receiver:
    """The owner's system. It answers with the statuses that a test gives it."""

    def __init__(self, *statuses: int, headers: dict[str, str] | None = None) -> None:
        self.statuses, self.headers = list(statuses), headers or {}
        self.got: list[httpx.Request] = []
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self._answer))

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.got.append(request)
        return httpx.Response(self.statuses.pop(0) if self.statuses else 200, headers=self.headers)

    def types(self) -> list[str]:
        return [json.loads(r.content)["type"] for r in self.got]


@pytest.fixture
def hooks(pool: Pool) -> Webhooks:
    return Webhooks(pool, KEY, private=True)


@pytest.fixture
async def hook(hooks: Webhooks) -> NewWebhook:
    return await hooks.add(PERSON, URL)


_WAIT = "SELECT next_try_at - clock_timestamp() FROM webhook_messages"


async def _due_now(pool: Pool) -> None:
    await pool.execute(
        "UPDATE webhook_messages SET next_try_at = clock_timestamp() WHERE next_try_at IS NOT NULL"
    )


async def test_a_held_payment_is_announced_and_the_signature_fits(
    hooks: Webhooks, hook: NewWebhook, checks: Checks, pay: Pay
) -> None:
    receiver = Receiver()
    held = await checks.check(AGENT, pay(0.6))
    await checks.answer(PERSON, held.decision_id, approve=True)
    assert await hooks.send_due(receiver.http) == 3
    assert sorted(receiver.types()) == ["hold.closed", "hold.opened", "webhook.added"]
    library = Library(hook.secret)
    for request in receiver.got:
        told = library.verify(request.content.decode(), dict(request.headers))
        assert set(told) == {"type", "timestamp", "data"}
        assert len(request.content) < 20_000
    opened = next(json.loads(r.content) for r in receiver.got if b"hold.opened" in r.content)
    assert opened["data"]["decision"]["decision_id"] == held.decision_id
    assert opened["data"]["if_no_answer"] == "Nothing is paid."
    assert not any(b"tk1." in r.content for r in receiver.got), "the token is for the agent only"
    assert await hooks.send_due(receiver.http) == 0, "each is sent once if it arrives"


async def test_a_changed_message_or_another_secret_does_not_verify(
    hooks: Webhooks, hook: NewWebhook
) -> None:
    receiver = Receiver()
    await hooks.send_due(receiver.http)
    [request] = receiver.got
    headers, text = dict(request.headers), request.content.decode()
    assert Library(hook.secret).verify(text, headers)
    other = await hooks.add(PERSON, URL)
    assert other.secret != hook.secret
    for secret, body in ((other.secret, text), (hook.secret, text.replace("added", "gone"))):
        with pytest.raises(Exception, match="No matching signature"):
            Library(secret).verify(body, headers)


async def test_a_failed_message_is_tried_again_later_with_the_same_id(
    hooks: Webhooks, hook: NewWebhook, pool: Pool
) -> None:
    receiver = Receiver(500, 302, 200)
    waits = []
    for _ in range(2):
        assert await hooks.send_due(receiver.http) == 1
        assert await hooks.send_due(receiver.http) == 0, "it must wait"
        waits.append(
            await pool.fetchval("SELECT next_try_at - clock_timestamp() FROM webhook_messages")
        )
        assert (await hooks.list(PERSON))[0].last_problem
        await _due_now(pool)
    assert waits[0] < timedelta(seconds=6) < timedelta(minutes=4) < waits[1]
    assert await hooks.send_due(receiver.http) == 1
    assert len({r.headers["webhook-id"] for r in receiver.got}) == 1
    assert (await hooks.list(PERSON))[0].last_problem is None
    assert await pool.fetchval("SELECT delivered_at FROM webhook_messages")


async def test_we_give_up_after_the_last_try(hooks: Webhooks, hook: NewWebhook, pool: Pool) -> None:
    receiver = Receiver(*[503] * 50)
    while await hooks.send_due(receiver.http):
        await _due_now(pool)
    assert len(receiver.got) == len(WAITS) + 1
    assert "503" in str((await hooks.list(PERSON))[0].last_problem)


async def test_a_receiver_can_ask_for_more_time_or_for_no_more_messages(
    hooks: Webhooks, hook: NewWebhook, pool: Pool
) -> None:
    receiver = Receiver(429, headers={"retry-after": "3600"})
    await hooks.send_due(receiver.http)
    wait = await pool.fetchval(_WAIT)
    assert timedelta(minutes=59) < wait < timedelta(minutes=61)
    await _due_now(pool)
    await hooks.send_due(Receiver(410).http)
    assert await hooks.list(PERSON) == []


async def test_a_message_is_sent_again_if_the_worker_stops_in_the_middle(
    hooks: Webhooks, hook: NewWebhook, pool: Pool
) -> None:
    class Crash(BaseException):
        pass

    def crash(_: httpx.Request) -> httpx.Response:
        raise Crash

    async with httpx.AsyncClient(transport=httpx.MockTransport(crash)) as http:
        with pytest.raises(Crash):
            await hooks.send_due(http)
    await _due_now(pool)
    receiver = Receiver()
    assert await hooks.send_due(receiver.http) == 1


async def test_a_removed_webhook_gets_nothing_more(
    hooks: Webhooks, hook: NewWebhook, checks: Checks, pay: Pay
) -> None:
    await checks.check(AGENT, pay(0.6))
    await hooks.remove(PERSON, hook.webhook_id)
    await checks.check(AGENT, pay(0.7))
    receiver = Receiver()
    await hooks.send_due(receiver.http)
    assert receiver.got == []
    with pytest.raises(TillkeeperError, match="not_found"):
        await hooks.remove(PERSON, hook.webhook_id)


async def test_nothing_is_announced_if_the_step_fails(
    hooks: Webhooks, hook: NewWebhook, checks: Checks, pay: Pay, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("the database went away")

    receiver = Receiver()
    await hooks.send_due(receiver.http)
    with monkeypatch.context() as patch:
        patch.setattr("tillkeeper.service.checks.announce", broken)
        with pytest.raises(RuntimeError):
            await checks.check(AGENT, pay(0.6))
    assert await hooks.send_due(receiver.http) == 0


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.1.2.3", "192.168.0.10", "169.254.169.254", "::1", "fd00::1",
     "::ffff:10.0.0.1", "224.0.0.1", "100.64.0.1", "::127.0.0.1", "64:ff9b::a00:1",
     "2002:7f00:1::"],
)  # fmt: skip
async def test_private_addresses_are_refused(address: str) -> None:
    with pytest.raises(NotSent, match="public internet"):
        await find_address(address, 443)


async def test_a_name_that_points_inside_is_refused_and_a_public_one_is_kept(
    hook: NewWebhook, pool: Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker connects to the address it checked, and not to a second answer for the name."""
    answers = [["93.184.215.14", "10.0.0.1"], ["93.184.215.14"], ["10.0.0.1"]]

    async def look_up(_self: Any, _host: str, port: int, **_: Any) -> list[Any]:
        return [(socket.AF_INET, 0, 0, "", (ip, port)) for ip in answers.pop(0)]

    monkeypatch.setattr("asyncio.base_events.BaseEventLoop.getaddrinfo", look_up)
    hooks, receiver = Webhooks(pool, KEY), Receiver()
    await hooks.send_due(receiver.http)
    assert receiver.got == []
    assert "public internet" in str((await hooks.list(PERSON))[0].last_problem)
    await _due_now(pool)
    await hooks.send_due(receiver.http)
    [request] = receiver.got
    assert request.url.host == "93.184.215.14"
    assert request.headers["host"] == "owner.example"
    assert request.extensions["sni_hostname"] == "owner.example"


@pytest.mark.parametrize(
    "url",
    ["http://owner.example/", "ftp://owner.example", "https://", "owner.example",
     "https://me:pw@owner.example", "https://owner.example:99999"],
)  # fmt: skip
async def test_only_a_plain_https_address_is_accepted(pool: Pool, url: str) -> None:
    with pytest.raises(TillkeeperError) as error:
        await Webhooks(pool, KEY).add(PERSON, url)
    assert error.value.code is ErrorCode.INVALID_REQUEST


async def test_an_owner_has_a_limited_number_of_webhooks(hooks: Webhooks) -> None:
    for _ in range(MOST_WEBHOOKS):
        await hooks.add(PERSON, URL)
    with pytest.raises(TillkeeperError):
        await hooks.add(PERSON, URL)


async def test_the_secret_is_shown_once_and_never_stored(api: Api, pool: Pool) -> None:
    reply = await api.http.post("/v1/webhooks", json={"url": URL}, headers=api.person)
    assert reply.status_code == 200
    secret = reply.json()["secret"].removeprefix("whsec_")
    listed = await api.http.get("/v1/webhooks", headers=api.person)
    assert "secret" not in listed.text
    for table in ("webhooks", "webhook_messages", "events"):
        rows = await pool.fetch(f"SELECT t::text AS row FROM {table} t")  # noqa: S608
        assert not any(secret in row["row"] for row in rows)
    path = f"/v1/webhooks/{reply.json()['webhook_id']}"
    assert (await api.http.delete(path, headers=api.person)).status_code == 204
    assert (await api.http.get("/v1/webhooks", headers=api.person)).json() == []


async def test_old_messages_are_deleted(
    hooks: Webhooks, hook: NewWebhook, pool: Pool, time_passes: TimeMachine
) -> None:
    await hooks.send_due(Receiver().http)
    assert await hooks.forget_old() == 0
    await time_passes(timedelta(days=8))
    assert await hooks.forget_old() == 1
