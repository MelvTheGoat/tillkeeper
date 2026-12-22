"""What the service would know about payees and prices from everyone together, kept in memory.

The live service reads the same facts from its database. Here they are built up payment by payment,
so that nothing from the future is used.
"""

import statistics
from collections import defaultdict, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from tillkeeper.risk.features import FEWEST_OWNERS
from tillkeeper.risk.memory import DAY, NO_PRICE_FACTS, PayeeFacts, PriceFacts, offer_of

LINK_WINDOW = 7 * DAY


@dataclass
class Books:
    """Facts about every payee and offer."""

    public: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    """What the public chain shows, for each payee."""
    owners_of: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    paid_by: dict[tuple[str, str], dict[str, int]] = field(
        default_factory=lambda: defaultdict(lambda: defaultdict(int))
    )
    """Payments by owner and payee, for each agent."""
    prices: dict[str, dict[str, float]] = field(default_factory=lambda: defaultdict(dict))
    """The last price that each owner paid, for each offer."""
    new_payees: dict[str, deque[tuple[float, str, str]]] = field(
        default_factory=lambda: defaultdict(deque)
    )
    """New payees of each owner: when, who, and who gave them their first money."""

    def payee(self, owner: str, agent: str, payee: str, at: float) -> PayeeFacts:
        """Return what is known about a payee."""
        by_agent = self.paid_by.get((owner, payee), {})
        public = self.public.get(payee, {})
        funder = public.get("funder")
        others = self.owners_of.get(payee, set())
        return PayeeFacts(
            owner_count=sum(by_agent.values()) - by_agent.get(agent, 0),
            others=len(others) - (owner in others),
            first_seen=public.get("first_seen"),
            payers_per_day=public.get("payers_per_day"),
            repeat_share=public.get("repeat_share"),
            funder=funder,
            linked=self._linked(owner, payee, funder, at),
        )

    def _linked(self, owner: str, payee: str, funder: str | None, at: float) -> int:
        if funder is None:
            return 0
        seen = self.new_payees[owner]
        while seen and seen[0][0] < at - LINK_WINDOW:
            seen.popleft()
        return sum(f == funder and p != payee for _, p, f in seen)

    def price(self, owner: str, resource: str | None) -> PriceFacts:
        """Return what other owners pay for the same offer."""
        offer = offer_of(resource)[1]
        if offer is None or offer not in self.prices:
            return NO_PRICE_FACTS
        others = [usd for name, usd in self.prices[offer].items() if name != owner]
        if len(others) < FEWEST_OWNERS:
            return NO_PRICE_FACTS
        return PriceFacts(statistics.median(others), len(others))

    def learn(
        self, owner: str, agent: str, at: float, usd: float, payee: str, resource: str | None
    ) -> None:
        """Remember a payment that was let through."""
        by_agent = self.paid_by[owner, payee]
        if not by_agent:
            funder = self.public.get(payee, {}).get("funder")
            if funder is not None:
                self.new_payees[owner].append((at, payee, funder))
        by_agent[agent] += 1
        self.owners_of[payee].add(owner)
        offer = offer_of(resource)[1]
        if offer is not None:
            self.prices[offer][owner] = usd


def public_facts(wallets: Iterable[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """Index wallets by address."""
    return {w["address"]: w for w in wallets}
