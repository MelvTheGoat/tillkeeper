"""Go through past payments in order, and see each one as the risk model would have seen it."""

import heapq
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import replace
from itertools import count

from tillkeeper.contracts import Policy, Verdict
from tillkeeper.replay import Past
from tillkeeper.risk.memory import (
    NO_PAYEE_FACTS,
    NO_PRICE_FACTS,
    AgentMemory,
    Around,
    Asked,
    over_quote,
)
from tillkeeper.risk.model import Risk, RiskModel
from tillkeeper.service.rules import approval_limit, value_of
from tillkeeper_research.books import Books


class Watcher:
    """The memory of every agent, and the books that everyone shares."""

    def __init__(self, books: Books, policies: Mapping[str, Policy]) -> None:
        self.books = books
        self.memories: dict[tuple[str, str], AgentMemory] = defaultdict(AgentMemory)
        self._policies = policies
        self._news: list[tuple[float, int, tuple[str, str], str, str]] = []
        """Reports that have not arrived yet: when, a number to sort by, and what they say."""
        self._number = count()

    def look(self, past: Past) -> Asked:
        """Return what a model may see for this payment, just before it is made."""
        request, at = past.request, past.at.timestamp()
        self._hear_until(at)
        policy = self._policies[request.owner]
        limit = approval_limit(policy, past.agent)
        around = Around(
            at=at,
            usd=float(value_of(request, policy) or 0),
            approval_limit=None if limit is None else float(limit),
            place=past.place,
            payee=self.books.payee(request.owner, past.agent, request.payee, at),
            price=self.books.price(request.owner, request.resource),
        )
        return request, self.memories[request.owner, past.agent], around

    def learn(self, past: Past) -> None:
        """Remember a payment that was let through."""
        request, at = past.request, past.at.timestamp()
        usd = float(value_of(request, self._policies[request.owner]) or 0)
        key = (request.owner, past.agent)
        self.memories[key].learn(
            at, usd, request.payee, request.resource, past.place, over_quote(request)
        )
        self.books.learn(*key, at, usd, request.payee, request.resource)
        if past.reported is not None and past.reported_at is not None:
            news = (past.reported_at.timestamp(), next(self._number), key, request.payee)
            heapq.heappush(self._news, (*news, past.reported))

    def _hear_until(self, at: float) -> None:
        while self._news and self._news[0][0] <= at:
            _, _, key, payee, outcome = heapq.heappop(self._news)
            self.memories[key].hear(payee, outcome)

    def watch(self, pasts: Iterable[Past]) -> Iterator[Asked]:
        """Go through payments as if all of them had been allowed."""
        for past in pasts:
            yield self.look(past)
            self.learn(past)


def without_chain(asked: Asked) -> Asked:
    """Take away what only a view of the public chain can tell about the payee."""
    request, memory, around = asked
    payee = replace(
        NO_PAYEE_FACTS, owner_count=around.payee.owner_count, others=around.payee.others
    )
    return request, memory, replace(around, payee=payee)


def alone(asked: Asked) -> Asked:
    """Take away what an installation with one owner and no view of the chain cannot know."""
    request, memory, around = asked
    own = replace(NO_PAYEE_FACTS, owner_count=around.payee.owner_count)
    return request, memory, replace(around, payee=own, price=NO_PRICE_FACTS)


class ModelDesk:
    """Lets a model judge payments, and remembers only those that were let through."""

    def __init__(self, model: RiskModel, watcher: Watcher, *, outside: bool = False) -> None:
        """Set up the desk. With `outside` it also uses the chain and other owners."""
        self._model, self._watcher, self._outside = model, watcher, outside

    def judge(self, past: Past, choose: Callable[[float], Verdict] | None = None) -> Risk:
        """Return the risk of a payment that is about to be made."""
        asked = self._watcher.look(past)
        return self._model.judge(*(asked if self._outside else alone(asked)), choose)

    def learn(self, past: Past) -> None:
        """Remember a payment that was let through."""
        self._watcher.learn(past)
