"""The HTTP API."""

import asyncio
import logging
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Annotated

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import APIRouter, Depends, FastAPI, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import Field
from redis.asyncio import Redis
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from tillkeeper.contracts import (
    ERRORS,
    AllowanceReply,
    Budget,
    Decision,
    ErrorCode,
    ErrorResponse,
    Me,
    OutcomeBody,
    OutcomeKind,
    OwnerWarning,
    PayeeView,
    PaymentRequest,
    SpendForecast,
    TillkeeperError,
    not_in_format,
)
from tillkeeper.contracts.types import Contract, Name, PayeeId
from tillkeeper.limit_body import LimitBody
from tillkeeper.mcp_server import McpOverHttp
from tillkeeper.service import allowance, login, reviews
from tillkeeper.service.checks import Checks
from tillkeeper.service.config import Settings, Shop, read_settings
from tillkeeper.service.db import GONE, Pool, connect, migrate
from tillkeeper.service.history import AgentView, PastDecision, list_agents, newest_decisions
from tillkeeper.service.limits import RateLimits
from tillkeeper.service.login import AgentCaller, PersonCaller
from tillkeeper.service.metrics import Timed
from tillkeeper.service.models import keep_current, load_live
from tillkeeper.service.owner import (
    OwnerActions,
    Stop,
    read_budget,
)
from tillkeeper.service.paid_checks import (
    REQUIRED,
    RESPONSE,
    SIGNATURE,
    PaidCheck,
    PaidCheckBody,
    PaymentNeeded,
    as_request,
    sell_check,
)
from tillkeeper.service.payees import look_up
from tillkeeper.service.questions import Held
from tillkeeper.service.risk import place_of
from tillkeeper.service.sanctions import loaded_list
from tillkeeper.service.settle import Settler, make_settler
from tillkeeper.service.spending import forecast_spending
from tillkeeper.service.watch import list_warnings
from tillkeeper.service.webhooks import NewWebhook, Webhook, WebhookBody, Webhooks

log = logging.getLogger("tillkeeper")
LARGEST_BODY = 1_000_000
"""In bytes. A policy can be the largest: up to 200,000 characters."""
LONGEST_QUESTION = 10
"""Seconds that the database may take for one step. The client gives up after as many."""
ANSWERS_PER_CONNECTION = 100
"""On average. After about this many, a caller is asked to connect again."""


@dataclass(frozen=True)
class Service:
    """The parts that a request may need."""

    pool: Pool
    token_key: Ed25519PrivateKey
    checks: Checks
    settler: Settler
    owner: OwnerActions
    webhooks: Webhooks
    limits: RateLimits
    http: httpx.AsyncClient
    shop: Shop | None = None
    sanctions_within: timedelta | None = None


def get_service(request: Request) -> Service:
    """Return the running service."""
    service: Service = request.app.state.service
    return service


def _key(request: Request) -> str:
    kind, _, key = request.headers.get("authorization", "").partition(" ")
    if kind.lower() != "bearer" or not key:
        raise TillkeeperError(ErrorCode.NOT_LOGGED_IN)
    return key


async def agent_only(request: Request) -> AgentCaller:
    """Accept only an agent's key."""
    service = get_service(request)
    async with service.pool.acquire() as connection:
        agent = await login.read_agent(connection, _key(request))
    await service.limits.for_agent(agent.key_id)
    return replace(agent, place=place_of(request.client.host if request.client else None))


async def person_only(request: Request) -> PersonCaller:
    """Accept only a person's login. An agent's valid key is told that it may not do this."""
    key, service = _key(request), get_service(request)
    async with service.pool.acquire() as connection:
        if key.startswith(f"{login.AGENT_PREFIX}_"):
            await login.read_agent(connection, key)
            raise TillkeeperError(ErrorCode.NOT_ALLOWED)
        person = await login.read_person(connection, key)
    await service.limits.for_person(person.owner, person.name)
    return person


async def anyone(request: Request) -> AgentCaller | PersonCaller:
    """Accept an agent or a person."""
    if _key(request).startswith(f"{login.AGENT_PREFIX}_"):
        return await agent_only(request)
    return await person_only(request)


ServiceArg = Annotated[Service, Depends(get_service)]
Agent = Annotated[AgentCaller, Depends(agent_only)]
Person = Annotated[PersonCaller, Depends(person_only)]
Anyone = Annotated[AgentCaller | PersonCaller, Depends(anyone)]
DecisionId = Annotated[str, Path(pattern=r"^dec_[0-9a-f]{24}$")]
Payee = Annotated[PayeeId, Query()]


class LoginBody(Contract):
    """A person's login."""

    owner: Name
    name: Name
    password: Annotated[str, Field(max_length=login.LONGEST_PASSWORD)]


class LoginReply(Contract):
    """A key for this session. It stops working after 12 hours."""

    session_key: str


class AnswerBody(Contract):
    """A person's answer to a held payment."""

    approve: bool


class ReviewBody(Contract):
    """What a person says about a payment afterwards."""

    fine: bool
    """False if it was a mistake, a trick or bad value."""


class PolicyBody(Contract):
    """A policy as TOML text."""

    text: Annotated[str, Field(max_length=200_000)]


class PolicyReply(Contract):
    """The policy in force."""

    version: int
    text: str


class KeyBody(Contract):
    """The agent that needs a key."""

    agent: Name


class KeyReply(Contract):
    """A new key. It is shown only once."""

    key_id: str
    agent: Name
    key: str


def _for_person(decision: Decision) -> Decision:
    """Leave out the token. It is for the agent, and a person has no use for it."""
    return decision.model_copy(update={"approval_token": None, "token_expires_at": None})


async def spread(response: Response) -> None:
    """Ask the caller to reconnect now and then.

    A caller keeps its connection, and so keeps talking to the same process. Without this, one busy
    process can do nearly all the work. A new connection goes to a process that has time for it.
    """
    if secrets.randbelow(ANSWERS_PER_CONNECTION) == 0:
        response.headers["connection"] = "close"


agents = APIRouter(prefix="/v1", tags=["agents"], dependencies=[Depends(spread)])
people = APIRouter(prefix="/v1", tags=["people"])
strangers = APIRouter(prefix="/v1", tags=["without an account"])


@agents.get("/me")
async def who_am_i(agent: Agent) -> Me:
    """See which agent this key belongs to."""
    return Me(owner=agent.owner, agent=agent.agent)


@agents.post("/checks")
async def check_payment(
    service: ServiceArg, agent: Agent, payment: PaymentRequest, dry_run: bool = False
) -> Decision:
    """Ask if a payment may be made.

    With `dry_run` you only see what the answer would be. No money is set aside, there is no
    approval token, and nothing is recorded.
    """
    if dry_run:
        return await service.checks.preview(agent, payment)
    return await service.checks.check(agent, payment)


@agents.get("/decisions/{decision_id}")
async def get_decision(service: ServiceArg, caller: Anyone, decision_id: DecisionId) -> Decision:
    """Read a decision. After a person approves a held payment, this returns the token."""
    if isinstance(caller, AgentCaller):
        return await service.checks.get(caller.owner, caller.agent, decision_id)
    return _for_person(await service.checks.get(caller.owner, None, decision_id))


@agents.post("/decisions/{decision_id}/outcome", status_code=204)
async def report_outcome(
    service: ServiceArg, agent: Agent, decision_id: DecisionId, body: OutcomeBody
) -> None:
    """Report what happened after a payment."""
    is_news = await service.checks.report(agent, decision_id, body.outcome.value)
    if is_news and body.outcome is OutcomeKind.PAYMENT_FAILED:
        await service.settler.look_now(decision_id)


@agents.get("/budget")
async def get_budget(service: ServiceArg, caller: Anyone, agent: Name | None = None) -> Budget:
    """See what an agent may still spend. An agent sees only its own budget."""
    return await read_budget(service.pool, caller.owner, _whose(caller, agent))


def _whose(caller: AgentCaller | PersonCaller, agent: str | None) -> str:
    """Return the agent that is asked about. An agent may only ask about itself."""
    if isinstance(caller, AgentCaller):
        if agent not in (None, caller.agent):
            raise TillkeeperError(ErrorCode.NOT_ALLOWED)
        return caller.agent
    if agent is None:
        raise TillkeeperError(ErrorCode.INVALID_REQUEST, "agent: say which agent")
    return agent


@agents.get("/allowance")
async def get_allowance(service: ServiceArg, agent: Agent) -> AllowanceReply:
    """Get what this agent may spend while Tillkeeper cannot be reached. Keep it for that time."""
    return await allowance.give(service.pool, service.token_key, agent, service.sanctions_within)


@agents.get("/forecast")
async def get_forecast(
    service: ServiceArg, caller: Anyone, agent: Name | None = None
) -> SpendForecast:
    """See what an agent will probably spend, and when its budgets run out."""
    whose = _whose(caller, agent)
    await service.limits.for_forecast(caller.owner, whose)
    return await forecast_spending(service.pool, caller.owner, whose)


@agents.get("/payees")
async def look_up_payee(service: ServiceArg, caller: Anyone, payee: Payee) -> PayeeView:
    """See what is known about a payee before you pay it."""
    agent = caller.agent if isinstance(caller, AgentCaller) else None
    return await look_up(service.pool, caller.owner, agent, payee)


@people.post("/login")
async def log_in(service: ServiceArg, body: LoginBody) -> LoginReply:
    """Log in as a person."""
    await service.limits.for_login(body.owner, body.name)
    async with service.pool.acquire() as connection:
        key = await login.log_in(connection, body.owner, body.name, body.password)
    return LoginReply(session_key=key)


@people.post("/logout", status_code=204)
async def log_out(service: ServiceArg, person: Person) -> None:
    """End this session."""
    async with service.pool.acquire() as connection:
        await login.log_out(connection, person)


@people.get("/agents")
async def get_agents(service: ServiceArg, person: Person) -> list[AgentView]:
    """List your agents and their keys. The keys themselves are not shown."""
    return await list_agents(service.pool, person.owner)


@people.get("/decisions")
async def get_newest_decisions(
    service: ServiceArg, person: Person, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[PastDecision]:
    """List the newest payments that your agents asked for, with our answers."""
    return await newest_decisions(service.pool, person.owner, limit)


@people.get("/holds")
async def list_holds(service: ServiceArg, person: Person) -> list[Held]:
    """List payments that wait for an answer."""
    return await service.owner.holds(person)


@people.post("/holds/{decision_id}/answer")
async def answer_hold(
    service: ServiceArg, person: Person, decision_id: DecisionId, body: AnswerBody
) -> Decision:
    """Approve or refuse a held payment. Hard limits still apply after a yes."""
    return _for_person(await service.checks.answer(person, decision_id, approve=body.approve))


@people.get("/reviews")
async def list_reviews(service: ServiceArg, person: Person) -> list[reviews.Review]:
    """List a few paid payments, picked by chance. Please say if they were fine."""
    return await reviews.open_reviews(service.pool, person.owner)


@people.post("/decisions/{decision_id}/review", status_code=204)
async def review_payment(
    service: ServiceArg, person: Person, decision_id: DecisionId, body: ReviewBody
) -> None:
    """Say if a payment was fine. This works for every finished decision, and we learn from it."""
    await reviews.look_back(service.pool, person, decision_id, fine=body.fine)


@people.get("/policy")
async def get_policy(service: ServiceArg, person: Person) -> PolicyReply:
    """Read the policy in force."""
    version, text = await service.owner.policy(person)
    return PolicyReply(version=version, text=text)


@people.put("/policy")
async def set_policy(service: ServiceArg, person: Person, body: PolicyBody) -> PolicyReply:
    """Replace the policy. It applies to the next check."""
    await service.limits.for_policy(person.owner)
    version = await service.owner.set_policy(person, body.text)
    return PolicyReply(version=version, text=body.text)


@people.get("/stops")
async def list_stops(service: ServiceArg, person: Person) -> list[Stop]:
    """List the stop switches that are on."""
    return await service.owner.stops(person)


@people.post("/stops", status_code=204)
async def stop(service: ServiceArg, person: Person, body: Stop) -> None:
    """Stop an agent, a payee or everything."""
    await service.owner.set_stop(person, body, on=True)


@people.post("/stops/remove", status_code=204)
async def start(service: ServiceArg, person: Person, body: Stop) -> None:
    """Turn a stop switch off."""
    await service.owner.set_stop(person, body, on=False)


@people.get("/warnings")
async def get_warnings(
    service: ServiceArg, person: Person, days: Annotated[int, Query(ge=1, le=366)] = 7
) -> list[OwnerWarning]:
    """List warnings: budgets that run out soon, and agents that slowly spend more."""
    return await list_warnings(service.pool, person.owner, days)


@people.get("/webhooks")
async def list_webhooks(service: ServiceArg, person: Person) -> list[Webhook]:
    """List the addresses that hear about held payments and warnings."""
    return await service.webhooks.list(person)


@people.post("/webhooks")
async def add_webhook(service: ServiceArg, person: Person, body: WebhookBody) -> NewWebhook:
    """Add an address. The reply shows the secret for its signatures, only this once."""
    return await service.webhooks.add(person, body.url)


@people.delete("/webhooks/{webhook_id}", status_code=204)
async def remove_webhook(service: ServiceArg, person: Person, webhook_id: Name) -> None:
    """Stop sending messages to an address."""
    await service.webhooks.remove(person, webhook_id)


@people.post("/keys")
async def make_key(service: ServiceArg, person: Person, body: KeyBody) -> KeyReply:
    """Make a key for an agent."""
    key_id, key = await service.owner.make_key(person, body.agent)
    return KeyReply(key_id=key_id, agent=body.agent, key=key)


@people.delete("/keys/{key_id}", status_code=204)
async def revoke_key(service: ServiceArg, person: Person, key_id: Name) -> None:
    """Turn off an agent's key."""
    await service.owner.revoke_key(person, key_id)


@strangers.post("/paid-checks")
async def buy_check(
    service: ServiceArg, request: Request, response: Response, body: PaidCheckBody
) -> PaidCheck:
    """Without an account: pay for one check over x402, in test USDC. The answer is only advice."""
    if service.shop is None:
        raise TillkeeperError(ErrorCode.NOT_FOUND)
    url, wanted = str(request.url), as_request(body)
    if not (payment := request.headers.get(SIGNATURE)):
        raise PaymentNeeded(service.shop, url, "")
    await service.limits.for_strangers()
    answer, receipt = await sell_check(
        service.pool, service.http, service.shop, url, wanted, payment, service.sanctions_within
    )
    response.headers[RESPONSE] = receipt
    return answer


def _reply(error: TillkeeperError) -> JSONResponse:
    headers = {}
    if error.code is ErrorCode.TOO_MANY_REQUESTS:
        headers["Retry-After"] = "1"
    if error.code is ErrorCode.NOT_LOGGED_IN:
        headers["WWW-Authenticate"] = "Bearer"
    if isinstance(error, PaymentNeeded):
        headers[REQUIRED] = error.header
    body = error.response().model_dump(mode="json")
    return JSONResponse(body, status_code=error.status, headers=headers)


async def _show_error(_request: Request, error: Exception) -> Response:
    if isinstance(error, TillkeeperError):
        return _reply(error)
    if isinstance(error, RequestValidationError):
        return _reply(not_in_format((e["loc"][1:], e["msg"]) for e in error.errors()))
    log.error("unexpected error", exc_info=error)
    return _reply(TillkeeperError(ErrorCode.INTERNAL_ERROR))


async def _database_gone(_request: Request, error: Exception) -> Response:
    """Say that it may work again soon. The log needs one line for this, not a page."""
    log.error("the database does not answer: %s", type(error).__name__)
    return _reply(TillkeeperError(ErrorCode.UNAVAILABLE))


async def _in_our_format(_request: Request, error: Exception) -> Response:
    """Turn the framework's own errors into our format."""
    status = getattr(error, "status_code", 400)
    if status == 404:
        ours = TillkeeperError(ErrorCode.NOT_FOUND, "path: there is nothing at this address")
    elif status == 405:
        ours = TillkeeperError(ErrorCode.NOT_FOUND, "method: this address does not take it")
    else:
        ours = TillkeeperError(ErrorCode.INVALID_REQUEST, "body: this cannot be read as JSON")
    return _reply(ours)


class NotKept:
    """Tells everybody between us and the caller to keep no copy. Answers hold keys and tokens."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Add two headers to the answer."""

        async def add(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["cache-control"] = "no-store"
                headers["x-content-type-options"] = "nosniff"
            await send(message)

        await self._app(scope, receive, add if scope["type"] == "http" else send)


def make_app(settings: Settings | None = None) -> FastAPI:
    """Build the API."""

    @asynccontextmanager
    async def run(app: FastAPI) -> AsyncIterator[None]:
        config = settings or read_settings()
        tables = await connect(config.database_url, size=1)  # New tables may take their time.
        await migrate(tables)
        await tables.close()
        pool = await connect(config.database_url, longest=LONGEST_QUESTION)
        redis: Redis = Redis.from_url(config.redis_url, socket_timeout=0.25)
        http = httpx.AsyncClient(timeout=10)
        async with pool.acquire() as connection:
            checks = Checks(
                pool,
                config.token_key,
                await load_live(connection),
                sanctions_within=config.sanctions_within,
            )
        app.state.service = Service(
            pool=pool,
            token_key=config.token_key,
            checks=checks,
            settler=make_settler(pool, http, config),
            owner=OwnerActions(pool),
            webhooks=Webhooks(pool, config.webhook_key, private=config.private_webhooks),
            limits=RateLimits(redis, config.checks_per_second),
            http=http,
            shop=config.paid_checks,
            sanctions_within=config.sanctions_within,
        )
        async with mcp.sessions.run():
            watching = asyncio.create_task(keep_current(pool, checks.use))
            yield
            watching.cancel()
        await http.aclose()
        await redis.aclose()
        await pool.close()

    errors: dict[int | str, dict[str, type[ErrorResponse] | str]] = {
        status: {
            "model": ErrorResponse,
            "description": ", ".join(c.value for c, i in ERRORS.items() if i.status == status),
        }
        for status in (401, 402, 403, 404, 408, 409, 413, 422, 429, 500, 503)
    }
    app = FastAPI(
        title="Tillkeeper",
        version="1",
        summary="A risk check for AI agents that spend money.",
        lifespan=run,
        responses=errors,
        # The framework's help pages run scripts from another website, next to our API. The list of
        # all calls stays at /openapi.json.
        docs_url=None,
        redoc_url=None,
    )
    handler: Callable[[Request, Exception], Awaitable[Response]] = _show_error
    app.add_exception_handler(TillkeeperError, handler)
    app.add_exception_handler(RequestValidationError, handler)
    app.add_exception_handler(Exception, handler)
    app.add_exception_handler(HTTPException, _in_our_format)
    for gone in GONE:
        app.add_exception_handler(gone, _database_gone)
    app.add_middleware(LimitBody, largest=LARGEST_BODY)
    app.add_middleware(NotKept)
    app.add_middleware(Timed)
    app.include_router(agents)
    app.include_router(people)
    app.include_router(strangers)

    mcp = McpOverHttp(app)
    app.router.routes.append(Route("/mcp", mcp, include_in_schema=False))

    @app.get("/health", include_in_schema=False)
    async def health(service: ServiceArg) -> dict[str, str | None]:
        published = await loaded_list(service.pool)
        return {"status": "ok", "sanctions_list": published.isoformat() if published else None}

    return app
