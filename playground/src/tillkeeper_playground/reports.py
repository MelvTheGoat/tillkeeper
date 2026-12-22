"""A report on a visitor's own past payments. Nothing of it is kept.

The visitor's browser gives payees and agents other names before it sends them, so we never see the
real ones. The work takes some seconds of processor time, so it runs in a process of its own.
"""

import asyncio
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from multiprocessing import get_context
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints

from tillkeeper.contracts.types import Contract
from tillkeeper.own_data import Layout, Written, read_own_data
from tillkeeper.own_report import report_on
from tillkeeper.risk.model import load_model

MOST_ROWS = 10_000
MOST_WAITING = 5

Value = Annotated[str, StringConstraints(max_length=200)]


class OwnRow(Contract):
    """One payment. All values are text, as in the visitor's file."""

    at: Value
    payee: Value
    amount: Value
    currency: Value | None = None
    agent: Value | None = None
    bad: Literal["yes", "no"] | None = None


class OwnRows(Contract):
    """What the browser sends."""

    rows: Annotated[tuple[OwnRow, ...], Field(min_length=1, max_length=MOST_ROWS)]
    smallest: bool = False
    """The amounts are in the smallest unit, such as cents."""


def work_out(sent: OwnRows) -> dict[str, Any]:
    """Write the report. Raises `CannotRead` if the payments cannot be used."""
    layout = Layout(written=Written(amount="smallest" if sent.smallest else "normal"))
    rows = (row.model_dump(exclude_none=True) for row in sent.rows)
    data = read_own_data(rows, layout, most=MOST_ROWS)
    found: dict[str, Any] = report_on(data, load_model()).model_dump(mode="json")
    return found


class Busy(Exception):
    """Too many visitors wait for a report."""


@dataclass
class Reports:
    """Writes one report at a time."""

    _pool: ProcessPoolExecutor | None = None
    _waiting: int = 0
    _one_at_a_time: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def write(self, sent: OwnRows) -> dict[str, Any]:
        """Wait for the others, then write the report."""
        if self._waiting >= MOST_WAITING:
            raise Busy
        self._waiting += 1
        try:
            async with self._one_at_a_time:
                if self._pool is None:
                    # A fresh process, not a copy of this one with all its connections.
                    self._pool = ProcessPoolExecutor(1, mp_context=get_context("spawn"))
                try:
                    return await asyncio.get_running_loop().run_in_executor(
                        self._pool, work_out, sent
                    )
                except BrokenProcessPool as error:
                    self._pool = None
                    raise Busy from error
        finally:
            self._waiting -= 1

    def close(self) -> None:
        """Stop the process."""
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)
