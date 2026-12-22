"""The card gateway: answers the card company when a shop charges an agent's card.

The card company asks us, not the agent. So the agent cannot skip this check, and cannot say
anything that would change it. The company waits 2 seconds. A person needs longer, so a held
payment is declined at first. When the person has said yes, the next try of the same shop with the
same amount goes through, once.

It works only with test cards. A message about real money is always declined.
"""

import asyncio
import json
import logging
import os
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from tillkeeper.adapters import CannotRead, Fields
from tillkeeper.adapters.cards import NotSigned, check_signature, read_event
from tillkeeper.contracts import Decision, Verdict
from tillkeeper.limit_body import LimitBody
from tillkeeper.remote import LOCAL, Refused, Remote

log = logging.getLogger("tillkeeper")

ANSWER_WITHIN = 1.5
"""In seconds. The card company waits 2, and the answer has to travel back."""
STRIPE_VERSION = "2025-03-31.basil"
"""The version of the card company's format that our answer follows."""
LARGEST_BODY = 200_000
REMEMBER_HELD = 1000

type _Same = tuple[str, str, str, str]


class CardGateway:
    """Knows which agent has which card, and remembers which payments wait for a person."""

    def __init__(self, agents: Mapping[str, Remote], secret: str) -> None:
        """Set up the gateway. `agents` holds the agent of each card."""
        if not secret:
            raise ValueError("the secret of the webhook is missing")
        self._agents, self._secret = agents, secret
        self._held: dict[_Same, str] = {}
        """The decision of each payment that a person was asked about."""

    async def answer(self, request: Request) -> Response:
        """Answer one message of the card company."""
        body = await request.body()
        try:
            header = request.headers.get("stripe-signature", "")
            check_signature(body, header, self._secret, time.time())
            asked = read_event(body)
        except NotSigned as error:
            log.warning("a card message was refused: %s", error)
            return JSONResponse({"error": str(error)}, status_code=400)
        except CannotRead as error:
            log.warning("a card message cannot be read: %s", error)
            return _say(approved=False, why="cannot_read")
        if asked is None:
            return JSONResponse({"received": True})
        agent = self._agents.get(asked.card)
        if asked.real_money or agent is None:
            return _say(approved=False, why="real_money" if asked.real_money else "unknown_card")
        if asked.fields is None:
            return _say(approved=True, why="no_money")
        try:
            async with asyncio.timeout(ANSWER_WITHIN):
                decision = await self._decide(agent, asked.card, asked.fields)
        except (Refused, TimeoutError) as error:
            log.warning("a card payment was declined: %s", type(error).__name__)
            return _say(approved=False, why="no_answer")
        fine = decision.decision is Verdict.ALLOW
        return _say(approved=fine, why=decision.decision, decision_id=decision.decision_id)

    async def _decide(self, agent: Remote, card: str, fields: Fields) -> Decision:
        """Use the yes of a person if there is one. Otherwise ask for a check."""
        same = (card, fields["payee"], fields["amount"], fields["asset"])
        # Take it out first. Two tries at the same moment must not both use one yes.
        if (waiting := self._held.pop(same, None)) is not None:
            earlier = await agent.decision(waiting)
            if earlier.decision is Verdict.ALLOW and _still_good(earlier):
                return earlier
            if earlier.decision is Verdict.HOLD:
                self._remember(same, waiting)
                return earlier
        decision = await agent.check(fields)
        if decision.decision is Verdict.HOLD:
            self._remember(same, decision.decision_id)
        return decision

    def _remember(self, same: _Same, decision_id: str) -> None:
        while len(self._held) >= REMEMBER_HELD:
            del self._held[next(iter(self._held))]
        self._held[same] = decision_id

    async def aclose(self) -> None:
        """Close the connections."""
        for agent in self._agents.values():
            await agent.__aexit__()


def _still_good(decision: Decision) -> bool:
    ends = decision.token_expires_at
    return ends is not None and ends.timestamp() > time.time()


def _say(*, approved: bool, why: str, decision_id: str | None = None) -> JSONResponse:
    """Answer in the card company's format. The metadata is shown next to the payment there."""
    about = {"tillkeeper": str(why)}
    if decision_id:
        about["tillkeeper_decision"] = decision_id
    return JSONResponse(
        {"approved": approved, "metadata": about}, headers={"Stripe-Version": STRIPE_VERSION}
    )


def make_app(gateway: CardGateway) -> Starlette:
    """Build the web app. It has one address for the card company."""

    @asynccontextmanager
    async def run(_: Starlette) -> AsyncIterator[None]:
        yield
        await gateway.aclose()

    async def health(_: Request) -> Response:
        return JSONResponse({"status": "ok"})

    routes = [Route("/health", health), Route("/cards", gateway.answer, methods=["POST"])]
    limit = Middleware(LimitBody, largest=LARGEST_BODY)
    return Starlette(routes=routes, lifespan=run, middleware=[limit])


def from_environment(env: Mapping[str, str] = os.environ) -> Starlette:
    """Read the settings.

    - `TILLKEEPER_URL`: where the service is.
    - `TILLKEEPER_CARDS`: a JSON file with the agent's key for each card. Keep it private.
    - `TILLKEEPER_CARD_SECRET`: the secret with which the card company signs its messages.
    """
    try:
        cards = json.loads(Path(env["TILLKEEPER_CARDS"]).read_text(encoding="utf-8"))
        secret = env["TILLKEEPER_CARD_SECRET"]
        agents = {
            card: Remote(env.get("TILLKEEPER_URL") or LOCAL, key) for card, key in cards.items()
        }
    except KeyError as error:
        raise SystemExit(f"Set {error.args[0]}. See docs/other-payments.md.") from error
    except (OSError, ValueError, AttributeError) as error:
        raise SystemExit("TILLKEEPER_CARDS must be a JSON file such as {card: key}.") from error
    return make_app(CardGateway(agents, secret))
