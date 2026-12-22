"""The policy file: what the owner allows. Only a person can change it."""

import tomllib
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, ValidationError, field_validator, model_validator

from tillkeeper.contracts.assets import find_asset
from tillkeeper.contracts.keys import p256_key
from tillkeeper.contracts.types import Contract, Currency, Money, Name, PositiveMoney, Share

MAX_WINDOW_HOURS = 24 * 366


class PolicyError(ValueError):
    """The policy file is not valid. The message says where."""


class WindowLimit(Contract):
    """The most that may be spent in any stretch of this many hours."""

    hours: Annotated[int, Field(gt=0, le=MAX_WINDOW_HOURS)]
    amount: PositiveMoney


class Limits(Contract):
    """Limits that always hold together. The tightest one wins."""

    per_payment: PositiveMoney | None = None
    windows: tuple[WindowLimit, ...] = ()

    @field_validator("windows")
    @classmethod
    def _one_limit_per_window(cls, windows: tuple[WindowLimit, ...]) -> tuple[WindowLimit, ...]:
        if len({w.hours for w in windows}) != len(windows):
            raise ValueError("list each number of hours once")
        return tuple(sorted(windows, key=lambda w: w.hours))


class Approval(Contract):
    """When a person must say yes."""

    above: PositiveMoney | None = None
    """For one payment above this amount."""
    new_payees_per_day: Money | None = None
    """When agents would spend more than this in 24 hours on payees that no person has approved.

    With "0", a person must approve every new payee.
    """
    times_quote: Annotated[float, Field(ge=1, le=100)] | None = None
    """When the price is more than this many times what the agent expected to pay."""
    answer_within_minutes: Annotated[int, Field(gt=0, le=7 * 24 * 60)] = 60


class Payees(Contract):
    """Who may be paid."""

    allowed: frozenset[str] = frozenset()
    blocked: frozenset[str] = frozenset()
    only_allowed: bool = False

    @field_validator("allowed", "blocked", mode="after")
    @classmethod
    def _lower_case_addresses(cls, payees: frozenset[str]) -> frozenset[str]:
        return frozenset(p.lower() if p.startswith(("0x", "0X")) else p for p in payees)

    @model_validator(mode="after")
    def _no_clash(self) -> Self:
        if self.allowed & self.blocked:
            raise ValueError("a payee cannot be both allowed and blocked")
        return self


class AssetAllowed(Contract):
    """One currency or token the owner lets agents use."""

    network: str
    asset: str

    @field_validator("asset", mode="after")
    @classmethod
    def _lower_case_addresses(cls, asset: str) -> str:
        return asset.lower() if asset.startswith(("0x", "0X")) else asset


class WhenDown(Contract):
    """A small allowance for known payees when Tillkeeper cannot be reached. Off by default."""

    allow_known_payees: bool = False
    per_payment: PositiveMoney | None = None
    total: PositiveMoney | None = None

    @model_validator(mode="after")
    def _needs_limits(self) -> Self:
        if self.allow_known_payees and (self.per_payment is None or self.total is None):
            raise ValueError("set per_payment and total to use this allowance")
        return self


class RiskSettings(Contract):
    """What the risk model may do."""

    act: bool = True
    """Let it hold and block payments. If not, it only shows its score."""


class Warnings(Contract):
    """When the owner gets a warning. A warning never stops a payment."""

    budget_chance: Annotated[float, Field(gt=0, le=1)] = 0.5
    """Warn if a budget will run out in the next 24 hours with at least this chance."""
    slow_drain_days: Annotated[int, Field(ge=0, le=10_000)] = 100
    """How often a slow-drain warning may be wrong: about once in this many days for each agent.
    A higher number means fewer false warnings, but later ones. 0 turns them off."""


class Reviews(Contract):
    """Payments that a person looks back at, so that we also learn from what was let through."""

    payments_a_week: Annotated[int, Field(ge=0, le=1000)] = 5
    """How many paid payments we pick by chance. 0 turns this off."""


class MandateKey(Contract):
    """A public key whose mandates the owner trusts. It is a key for ES256, on the curve P-256."""

    kid: Annotated[str, Field(min_length=1, max_length=200)]
    """The name of the key in the header of the mandate."""
    x: str
    y: str

    @model_validator(mode="after")
    def _is_a_key(self) -> Self:
        try:
            p256_key(self.x, self.y)
        except ValueError as error:
            raise ValueError("x and y are not a public key on the curve P-256") from error
        return self


class Mandates(Contract):
    """Signed documents that say what an agent may buy. A good one never makes a check less strict.

    docs/other-payments.md explains them.
    """

    required: bool = False
    """Block every payment that has no mandate."""
    keys: tuple[MandateKey, ...] = ()

    @model_validator(mode="after")
    def _check_keys(self) -> Self:
        if len({key.kid for key in self.keys}) != len(self.keys):
            raise ValueError("keys: use each kid once")
        if self.required and not self.keys:
            raise ValueError("keys: add at least one, or no mandate could ever be valid")
        return self


class CostSettings(Contract):
    """What mistakes cost this owner, in the owner's currency.

    What you leave out comes from `src/tillkeeper/risk/costs.toml`, which explains each number.
    """

    person_minute: Money | None = None
    minutes_to_answer: Annotated[float, Field(ge=0, le=1440)] | None = None
    unanswered_share: Share | None = None
    person_sees_it: Share | None = None
    stopped_task: Money | None = None
    follow_up_share: Share | None = None


class AgentPolicy(Contract):
    """Extra limits for one agent. They can only tighten the owner's limits."""

    parent: Name | None = None
    limits: Limits = Limits()
    approval_above: PositiveMoney | None = None
    """A person must say yes above this amount."""


class Policy(Contract):
    """Everything the owner allows."""

    version: Literal[1]
    currency: Currency
    limits: Limits
    approval: Approval = Approval()
    payees: Payees = Payees()
    risk: RiskSettings = RiskSettings()
    warnings: Warnings = Warnings()
    costs: CostSettings = CostSettings()
    reviews: Reviews = Reviews()
    mandates: Mandates = Mandates()
    assets: Annotated[tuple[AssetAllowed, ...], Field(min_length=1)]
    rates: dict[Currency, PositiveMoney] = Field(default_factory=dict)
    """What one unit of another currency is worth in the owner's currency."""
    when_down: WhenDown = WhenDown()
    agents: dict[Name, AgentPolicy] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.limits.windows:
            raise ValueError("limits.windows: set at least one, or an agent could spend it all")
        for allowed in self.assets:
            asset = find_asset(allowed.network, allowed.asset)
            if asset is None:
                raise ValueError(f"assets: {allowed.asset} on {allowed.network} is not known")
            if asset.currency != self.currency and asset.currency not in self.rates:
                raise ValueError(f"rates: set what one {asset.currency} is worth")
        for name in self.agents:
            self.family(name)
        if self.mandates.required and self.when_down.allow_known_payees:
            raise ValueError("mandates: when_down cannot check them, so use only one of the two")
        return self

    def family(self, agent: str) -> tuple[str, ...]:
        """Return the agent, its parent, its parent's parent and so on."""
        line = [agent]
        while (own := self.agents.get(line[-1])) and own.parent is not None:
            if own.parent not in self.agents:
                raise ValueError(f"agents.{line[-1]}.parent: no agent is called {own.parent}")
            if own.parent in line:
                raise ValueError(f"agents.{agent}.parent: these agents are parents of each other")
            line.append(own.parent)
        return tuple(line)


def read_policy(text: str) -> Policy:
    """Read a policy from TOML text. Errors say which line or field to fix."""
    try:
        return Policy.model_validate(tomllib.loads(text))
    except tomllib.TOMLDecodeError as error:
        raise PolicyError(f"This is not valid TOML: {error}") from error
    except ValidationError as error:
        lines = [
            f"{'.'.join(map(str, e['loc'])) or 'policy'}: {e['msg'].removeprefix('Value error, ')}"
            for e in error.errors()
        ]
        raise PolicyError("\n".join(lines)) from error


def load_policy(path: Path) -> Policy:
    """Read a policy file."""
    return read_policy(path.read_text(encoding="utf-8"))
