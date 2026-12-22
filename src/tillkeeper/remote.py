"""Talks to the API with an agent's key. The command line tool and the MCP server share it."""

import os
import re
from collections.abc import Mapping
from typing import Any, Self
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError

from tillkeeper.contracts import (
    Budget,
    Decision,
    ErrorBody,
    ErrorCode,
    ErrorResponse,
    Me,
    OutcomeKind,
    PayeeView,
    SpendForecast,
    TillkeeperError,
)

LOCAL = "http://127.0.0.1:8400"
_DECISION_ID = re.compile(r"dec_[0-9a-f]{24}")


class Refused(Exception):
    """The API did not do what we asked. Nothing may be paid."""

    def __init__(self, error: ErrorBody) -> None:
        super().__init__(f"{error.message} {error.next_step}")
        self.error = error

    @classmethod
    def because(cls, code: ErrorCode, *fields: str) -> Self:
        """Build one of the known errors."""
        return cls(TillkeeperError(code, *fields).response().error)


class Remote:
    """One agent's connection to the API."""

    def __init__(
        self, url: str, key: str, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=url,
            headers={"Authorization": f"Bearer {key}"},
            transport=transport,
            timeout=10,
        )

    @classmethod
    def from_environment(cls, env: Mapping[str, str] = os.environ) -> Self:
        """Use `TILLKEEPER_URL` and `TILLKEEPER_KEY`."""
        if not (key := env.get("TILLKEEPER_KEY")):
            raise Refused.because(ErrorCode.NOT_LOGGED_IN, "Set TILLKEEPER_KEY to the agent's key.")
        return cls(env.get("TILLKEEPER_URL") or LOCAL, key)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._http.aclose()

    async def check(self, payment: Mapping[str, Any], *, dry_run: bool = False) -> Decision:
        """Ask for a check. The owner and the agent come from the key."""
        me = self._read(Me, await self._ask("GET", "/v1/me"))
        body = {**payment, "owner": me.owner, "agent": me.agent}
        path = "/v1/checks?dry_run=true" if dry_run else "/v1/checks"
        return self._read(Decision, await self._ask("POST", path, body))

    async def decision(self, decision_id: str) -> Decision:
        """Read a decision again, for example to see if a person has answered."""
        return self._read(Decision, await self._ask("GET", _path(decision_id)))

    async def report(self, decision_id: str, outcome: OutcomeKind) -> None:
        """Say what happened after a payment."""
        await self._ask("POST", f"{_path(decision_id)}/outcome", {"outcome": outcome})

    async def forecast(self) -> SpendForecast:
        """See what this agent will probably spend."""
        return self._read(SpendForecast, await self._ask("GET", "/v1/forecast"))

    async def payee(self, payee: str) -> PayeeView:
        """See what is known about a payee."""
        return self._read(
            PayeeView, await self._ask("GET", f"/v1/payees?payee={quote(payee, safe='')}")
        )

    async def budget(self) -> Budget:
        """See what this agent may still spend."""
        return self._read(Budget, await self._ask("GET", "/v1/budget"))

    async def _ask(self, method: str, path: str, body: object = None) -> object:
        try:
            reply = await self._http.request(method, path, json=body)
            data = reply.json() if reply.content else None
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
            raise Refused.because(ErrorCode.UNAVAILABLE) from error
        if reply.is_success:
            return data
        raise Refused(self._read(ErrorResponse, data).error)

    @staticmethod
    def _read[T: BaseModel](kind: type[T], data: object) -> T:
        """Read an answer. If we cannot, we treat it as no answer."""
        try:
            return kind.model_validate(data)
        except ValidationError as error:
            raise Refused.because(ErrorCode.UNAVAILABLE) from error


def _path(decision_id: str) -> str:
    if not _DECISION_ID.fullmatch(decision_id):
        raise Refused.because(ErrorCode.INVALID_REQUEST, "decision_id: must look like dec_12ab...")
    return f"/v1/decisions/{decision_id}"
