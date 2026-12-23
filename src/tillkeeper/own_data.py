"""Read a file of somebody's own past payments: CSV, JSON lines or Parquet.

Every company names its columns in its own way. So a small mapping file says which column holds
what. A row that we cannot read is left out and listed. It is never guessed.
"""

import csv
import io
import json
import re
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import blake2b
from typing import Annotated, Any, Literal, Self

from pydantic import StringConstraints, ValidationError, model_validator

from tillkeeper.adapters import CannotRead
from tillkeeper.contracts import PaymentRequest, find_asset
from tillkeeper.contracts.assets import ASSETS, BASE_SEPOLIA, BASE_SEPOLIA_USDC
from tillkeeper.contracts.types import Contract
from tillkeeper.replay import Past

OWNER = "you"
SHOW_PROBLEMS = 10
YEARS = range(1970, 2101)
"""Payments of other years are a mistake in the file."""
YES = frozenset({"1", "true", "yes", "y", "t", "bad", "fraud", "chargeback"})
NO = frozenset({"", "0", "false", "no", "n", "f", "good", "ok"})
_NOT_IN_NAMES = re.compile(r"[^A-Za-z0-9._:\-]+")
_ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")

Column = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class Columns(Contract):
    """Which column holds what. The names on the left are ours, the values are yours."""

    at: Column = "at"
    """When the agent asked to pay."""
    payee: Column = "payee"
    amount: Column = "amount"
    currency: Column | None = "currency"
    agent: Column | None = "agent"
    resource: Column | None = "resource"
    """The web address or the name of what was bought."""
    task: Column | None = "task"
    quoted_amount: Column | None = "quoted_amount"
    """The price that the agent expected."""
    payee_name: Column | None = "payee_name"
    note: Column | None = "note"
    retry_key: Column | None = "retry_key"
    """The number of the order. If it comes twice, it counts as the same payment."""
    settled: Column | None = "settled"
    """If the money moved in the end."""
    bad: Column | None = "bad"
    """If the payment turned out to be fraud or a mistake."""


class Same(Contract):
    """What is the same in every row, if there is no column for it."""

    currency: str | None = None
    agent: str = "agent"


class Written(Contract):
    """How the values are written."""

    amount: Literal["normal", "smallest"] = "normal"
    """Such as 12.50, or 1250 in the smallest unit."""
    time: Literal["text", "seconds", "milliseconds"] = "text"
    """Such as 2026-12-22T10:00:00Z, or a number that counts from 1970."""
    bad: tuple[str, ...] | None = None
    """The words that mean that a payment was bad. All others mean that it was fine."""


class Layout(Contract):
    """The mapping file: how somebody's own file is laid out."""

    columns: Columns = Columns()
    same: Same = Same()
    written: Written = Written()

    @model_validator(mode="after")
    def _one_column_each(self) -> Self:
        names = [name for name in self.columns.model_dump().values() if name]
        if len(set(names)) != len(names):
            raise ValueError("columns: one column cannot hold two things")
        return self


@dataclass(frozen=True, slots=True)
class Row:
    """One payment of the file."""

    number: int
    """The row in the file. The first payment is 1."""
    past: Past
    payee: str
    """The payee as the file writes it."""
    agent: str
    bad: bool | None
    """If it turned out to be bad. Empty if the file does not say."""


@dataclass(frozen=True)
class OwnData:
    """Everything we could read, in the order of time."""

    rows: tuple[Row, ...]
    skipped: int
    problems: tuple[str, ...]
    """What was wrong with the first few rows that were left out."""


def read_layout(text: str) -> Layout:
    """Read a mapping file. Errors say which part to fix."""
    try:
        return Layout.model_validate(tomllib.loads(text))
    except tomllib.TOMLDecodeError as error:
        raise CannotRead(f"the mapping is not valid TOML: {error}") from error
    except ValidationError as error:
        first = error.errors()[0]
        place = ".".join(map(str, first["loc"]))
        raise CannotRead(f"mapping: {place}: {first['msg']}".replace(": :", ":")) from error


def rows_of(data: bytes, kind: str) -> Iterator[Mapping[str, Any]]:
    """Read the rows of a file. `kind` is how its name ends: csv, jsonl or parquet."""
    if kind == "parquet":
        return iter(_parquet(data))
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise CannotRead("the file is not written in UTF-8") from error
    if kind == "csv":
        head = text.partition("\n")[0]
        separator = max(",;\t", key=head.count)
        return iter(csv.DictReader(io.StringIO(text, newline=""), delimiter=separator))
    if kind in ("jsonl", "ndjson"):
        return _json_lines(text)
    raise CannotRead("the name of the file must end in .csv, .jsonl or .parquet")


def _json_lines(text: str) -> Iterator[Mapping[str, Any]]:
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line, parse_float=Decimal)
        except (ValueError, RecursionError) as error:
            raise CannotRead(f"line {number} is not valid JSON") from error
        if not isinstance(row, dict):
            raise CannotRead(f"line {number} is not a JSON object")
        yield row


def _parquet(data: bytes) -> Iterable[Mapping[str, Any]]:
    try:
        import polars
    except ImportError as error:
        raise CannotRead(
            "Parquet files need one more package. Install tillkeeper[parquet]"
        ) from error
    try:
        return polars.read_parquet(io.BytesIO(data)).iter_rows(named=True)
    except polars.exceptions.PolarsError as error:
        raise CannotRead("this is not a Parquet file") from error


class _Reader:
    """Turns rows into payments with one mapping."""

    def __init__(self, mapping: Layout) -> None:
        self._columns, self._same, self._written = mapping.columns, mapping.same, mapping.written

    def _text(self, row: Mapping[str, Any], name: str) -> str:
        column = getattr(self._columns, name)
        value = row.get(column) if column else None
        return "" if value is None else str(value).strip()

    def read(self, number: int, row: Mapping[str, Any]) -> Row:
        """Read one row. Raises `CannotRead` with the reason."""
        network, asset = self._asset(self._text(row, "currency") or self._same.currency or "")
        payee, agent = self._text(row, "payee"), self._text(row, "agent") or self._same.agent
        if not payee:
            raise CannotRead("the payee is missing")
        optional = {
            "resource": self._text(row, "resource")[:2048],
            "task": self._text(row, "task")[:4000],
            "payee_name": self._text(row, "payee_name")[:4000],
            "note": self._text(row, "note")[:4000],
        }
        quote = self._text(row, "quoted_amount")
        request = PaymentRequest(
            owner=OWNER,
            agent=name_of(agent),
            retry_key=name_of(self._text(row, "retry_key") or f"row-{number}"),
            payee=payee_of(payee, network),
            amount=self._units(self._text(row, "amount"), network, asset),
            asset=asset,
            network=network,
            quoted_amount=self._units(quote, network, asset, zero=True) if quote else None,
            **{name: value for name, value in optional.items() if value},
        )
        settled = self._yes_or_no(self._text(row, "settled"), "settled")
        past = Past(self._time(row), request.agent, request, settled=settled is not False)
        return Row(number, past, payee, agent, self._bad(row))

    @staticmethod
    def _asset(currency: str) -> tuple[str, str]:
        """Replay tokens as test USDC, and everything else as money on a card."""
        name = currency.upper()
        if name in ("USDC", BASE_SEPOLIA_USDC.upper()):
            return BASE_SEPOLIA, BASE_SEPOLIA_USDC
        if find_asset("card", name) is None:
            known = ", ".join(a.symbol for a in ASSETS if a.network != "bank")
            raise CannotRead(f"we do not know the currency {currency[:20]!r}. Known: {known}")
        return "card", name

    def _units(self, text: str, network: str, asset: str, *, zero: bool = False) -> int:
        known = find_asset(network, asset)
        try:
            amount = Decimal(text)
        except InvalidOperation:
            amount = Decimal("NaN")
        if known is None or not amount.is_finite() or len(text) > 40:
            raise CannotRead(f"{text[:20]!r} is not an amount such as 12.50")
        units = amount if self._written.amount == "smallest" else amount.scaleb(known.decimals)
        if units != units.to_integral_value():
            raise CannotRead(
                f"{text[:20]} is not a whole number of the smallest unit of {known.symbol}"
            )
        if units < 0 or (units == 0 and not zero):
            raise CannotRead("the amount must be more than zero")
        return int(units)

    def _time(self, row: Mapping[str, Any]) -> datetime:
        value = row.get(self._columns.at)
        if not isinstance(value, datetime):
            text = "" if value is None else str(value).strip()
            try:
                if self._written.time == "text":
                    value = datetime.fromisoformat(text)
                else:
                    size = 1 if self._written.time == "seconds" else 1000
                    value = datetime.fromtimestamp(float(text) / size, UTC)
            except (ValueError, OverflowError, OSError) as error:
                raise CannotRead(f"{text[:40]!r} is not a time that we can read") from error
        if value.year not in YEARS:
            raise CannotRead(f"the year must be between {YEARS[0]} and {YEARS[-1]}")
        return value if value.tzinfo else value.replace(tzinfo=UTC)

    def _yes_or_no(self, text: str, name: str) -> bool | None:
        if not text and name == "settled":
            return None
        word = text.lower()
        if word in YES | NO:
            return word in YES
        raise CannotRead(f"{name}: {text[:20]!r} is neither yes nor no")

    def _bad(self, row: Mapping[str, Any]) -> bool | None:
        if self._columns.bad is None or self._columns.bad not in row:
            return None
        text = self._text(row, "bad")
        if self._written.bad is not None:
            return text.lower() in {word.lower() for word in self._written.bad}
        return self._yes_or_no(text, "bad")


def name_of(text: str) -> str:
    """Turn any text into a name that is safe to log. Two texts never get the same name."""
    safe = _NOT_IN_NAMES.sub("-", text).strip("-._:")[:100]
    return (
        safe
        if safe == text
        else f"{safe or 'id'}-{blake2b(text.encode(), digest_size=4).hexdigest()}"
    )


def payee_of(text: str, network: str) -> str:
    """Return the payee in the form of its network.

    The check never looks at the shape of an address. So a number, a hashed ID or an address from
    another network can stand in as an address that is made from its hash.
    """
    if network == "card":
        return name_of(text)
    if _ADDRESS.fullmatch(text):
        return text
    return "0x" + blake2b(text.encode(), digest_size=20).hexdigest()


def read_own_data(
    rows: Iterable[Mapping[str, Any]], mapping: Layout | None = None, *, most: int | None = None
) -> OwnData:
    """Read every row. Raises `CannotRead` if none of them, or too many, can be read."""
    reader, found, problems, skipped = _Reader(mapping or Layout()), list[Row](), list[str](), 0
    number = 0
    for number, row in enumerate(rows, 1):
        if most is not None and number > most:
            raise CannotRead(f"there are more than {most:,} payments in this file")
        try:
            found.append(reader.read(number, row))
        except (CannotRead, ValidationError) as error:
            skipped += 1
            why = error.errors()[0]["msg"] if isinstance(error, ValidationError) else str(error)
            if len(problems) < SHOW_PROBLEMS:
                problems.append(f"Row {number}: {why}")
    if not number:
        raise CannotRead("there are no payments in this file")
    if not found:
        raise CannotRead(f"no row could be read. {problems[0]}")
    found.sort(key=lambda row: row.past.at)
    return OwnData(tuple(found), skipped, tuple(problems))
