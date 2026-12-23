"""Small building blocks used by every format."""

import re
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
    WithJsonSchema,
)

VERSION: Literal["1"] = "1"

_UNITS = re.compile(r"[1-9][0-9]{0,30}")
_MONEY = re.compile(r"(0|[1-9][0-9]{0,17})(\.[0-9]{1,18})?")
MOST_MONEY = Decimal("9" * 18)
"""The largest whole amount that fits the format. A payment can ask for even more."""


def _read_units(value: Any) -> int:
    """Read a whole number of the smallest unit. Never accept a decimal point."""
    text = str(value) if type(value) is int else value
    if not isinstance(text, str) or not _UNITS.fullmatch(text):
        raise ValueError(
            "must be a whole number of the smallest unit, as text, and more than zero."
            ' For example, "12500" means 0.0125 USDC'
        )
    return int(text)


def _read_money(value: Any) -> Decimal:
    """Read an amount such as "2.50". Floats are refused because they lose cents."""
    text = format(value, "f") if isinstance(value, Decimal) and value.is_finite() else value
    if not isinstance(text, str) or not _MONEY.fullmatch(text):
        raise ValueError('must be an amount in quotes, such as "2.50"')
    return Decimal(text)


def show_money(value: Decimal) -> str:
    """Write an amount without extra zeros at the end."""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _read_quote(value: Any) -> int:
    """Read an amount that may also be zero."""
    is_zero = value == "0" or (type(value) is int and value == 0)
    return 0 if is_zero else _read_units(value)


Units = Annotated[
    int,
    BeforeValidator(_read_units),
    PlainSerializer(str, return_type=str),
    WithJsonSchema({"type": "string", "pattern": f"^{_UNITS.pattern}$"}),
]
"""An amount in the smallest unit of a currency or token, sent as text."""

Quote = Annotated[
    int,
    BeforeValidator(_read_quote),
    PlainSerializer(str, return_type=str),
    WithJsonSchema({"type": "string", "pattern": f"^(0|{_UNITS.pattern})$"}),
]
"""A price that somebody expected, in the smallest unit. "0" means it was thought to be free."""

Money = Annotated[
    Decimal,
    BeforeValidator(_read_money),
    PlainSerializer(show_money, return_type=str),
    WithJsonSchema({"type": "string", "pattern": f"^{_MONEY.pattern}$"}),
]
"""An amount in the owner's currency, sent as text."""

PositiveMoney = Annotated[Money, AfterValidator(lambda v: _more_than_zero(v))]

Name = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:\-]{0,127}$")]
"""An ID that is safe to log and show."""

NO_NUL = r"^[^\x00]*$"
"""For any text. Honest text never has the character with the number 0. Postgres cannot store it."""

PayeeId = Annotated[str, StringConstraints(min_length=1, max_length=256, pattern=r"^[^\s\x00]+$")]
"""A wallet address or an account ID."""

Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Time = AwareDatetime
Share = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


def _more_than_zero(value: Decimal) -> Decimal:
    if value <= 0:
        raise ValueError("must be more than zero")
    return value


class Contract(BaseModel):
    """Base for every format: unknown fields are refused and values cannot be changed."""

    model_config = ConfigDict(extra="forbid", frozen=True)
