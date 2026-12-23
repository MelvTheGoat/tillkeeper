"""The payment request: one format for every kind of payment."""

import re
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, StringConstraints, model_validator

from tillkeeper.contracts.types import (
    NO_NUL,
    VERSION,
    Contract,
    Name,
    PayeeId,
    Quote,
    Time,
    Units,
)

_EVM_ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")


class Role(StrEnum):
    """What a field may do. See docs/contracts.md for the trust rule."""

    IDENTITY = "identity"
    """Who is asking. Checked against the login, never believed on its own."""
    SUBJECT = "subject"
    """What would be paid. The approval token is tied to it, so a lie gives a useless token."""
    PROOF = "proof"
    """A signed document. It counts only after its signature is checked."""
    CLAIM = "claim"
    """Something the agent says. It can raise the risk. It can never lower it."""


class PayeeSource(StrEnum):
    """Where the agent says it got the payee from."""

    USER = "user"
    KNOWN_LIST = "known_list"
    TOOL_RESULT = "tool_result"
    WEB_PAGE = "web_page"
    UNKNOWN = "unknown"


Text = Annotated[str, StringConstraints(max_length=4000, pattern=NO_NUL)]
_ID: dict[str, JsonValue] = {"trust": Role.IDENTITY.value}
_SUBJECT: dict[str, JsonValue] = {"trust": Role.SUBJECT.value}
_PROOF: dict[str, JsonValue] = {"trust": Role.PROOF.value}
_CLAIM: dict[str, JsonValue] = {"trust": Role.CLAIM.value}


class PaymentRequest(Contract):
    """An agent asks: can I make this payment?"""

    version: Literal["1"] = Field(VERSION, json_schema_extra=_ID)
    owner: Name = Field(description="Who owns the budget.", json_schema_extra=_ID)
    agent: Name = Field(description="The agent that wants to pay.", json_schema_extra=_ID)
    parent_agent: Name | None = Field(
        None,
        description="The agent that started this one. They share a budget.",
        json_schema_extra=_ID,
    )
    retry_key: Name = Field(
        description="Send the same key when you retry the same payment. Use a new key for each"
        " new payment.",
        json_schema_extra=_ID,
    )

    payee: PayeeId = Field(
        description="Who gets the money: a wallet address or an account ID.",
        json_schema_extra=_SUBJECT,
    )
    resource: (
        Annotated[str, StringConstraints(min_length=1, max_length=2048, pattern=NO_NUL)] | None
    ) = Field(
        None,
        description="The web address or name of the thing being bought.",
        json_schema_extra=_SUBJECT,
    )
    amount: Units = Field(
        description='In the smallest unit. "12500" means 0.0125 USDC.', json_schema_extra=_SUBJECT
    )
    asset: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:\-]{3,128}$")] = Field(
        description="The token address, or a currency code such as USD.",
        json_schema_extra=_SUBJECT,
    )
    network: Annotated[
        str, StringConstraints(pattern=r"^([a-z0-9\-]{3,8}:[A-Za-z0-9_\-]{1,32}|card|bank)$")
    ] = Field(
        description='The network, such as "eip155:84532", or "card" or "bank".',
        json_schema_extra=_SUBJECT,
    )
    expires_at: Time | None = Field(
        None, description="When the seller's offer ends.", json_schema_extra=_SUBJECT
    )

    mandate: (
        Annotated[str, StringConstraints(min_length=1, max_length=65536, pattern=NO_NUL)] | None
    ) = Field(
        None,
        description="A signed document that says what the agent may buy.",
        json_schema_extra=_PROOF,
    )

    task: Text | None = Field(
        None, description="What the human asked for.", json_schema_extra=_CLAIM
    )
    quoted_amount: Quote | None = Field(
        None,
        description="The price the seller first gave, in the smallest unit."
        ' "0" means that the agent expected it to be free.',
        json_schema_extra=_CLAIM,
    )
    payee_name: Text | None = Field(
        None, description="The name of the payee, if you know it.", json_schema_extra=_CLAIM
    )
    payee_source: PayeeSource = Field(
        PayeeSource.UNKNOWN,
        description="Where the payee came from.",
        json_schema_extra=_CLAIM,
    )
    note: Text | None = Field(
        None, description="Any text sent along with the payment.", json_schema_extra=_CLAIM
    )

    @model_validator(mode="before")
    @classmethod
    def _use_lower_case_addresses(cls, data: object) -> object:
        """Write blockchain addresses one way, so the same address always matches."""
        if not isinstance(data, dict) or not str(data.get("network", "")).startswith("eip155:"):
            return data
        fixed = dict(data)
        for field in ("payee", "asset"):
            value = fixed.get(field)
            if isinstance(value, str) and _EVM_ADDRESS.fullmatch(value):
                fixed[field] = value.lower()
        return fixed

    @model_validator(mode="after")
    def _check_addresses(self) -> Self:
        if self.network.startswith("eip155:"):
            for field in ("payee", "asset"):
                if not _EVM_ADDRESS.fullmatch(getattr(self, field)):
                    raise ValueError(f"{field} must be a 0x address with 40 hex digits")
        if self.parent_agent == self.agent:
            raise ValueError("an agent cannot be its own parent")
        return self

    @classmethod
    def fields_with_role(cls, role: Role) -> frozenset[str]:
        """List the fields that have this role."""
        names = set()
        for name, field in cls.model_fields.items():
            extra = field.json_schema_extra
            if isinstance(extra, dict) and extra.get("trust") == role.value:
                names.add(name)
        return frozenset(names)

    def without_claims(self) -> "PaymentRequest":
        """Return the same payment with everything the agent merely says taken out."""
        fields = type(self).model_fields
        claims = self.fields_with_role(Role.CLAIM)
        return self.model_copy(update={name: fields[name].default for name in claims})
