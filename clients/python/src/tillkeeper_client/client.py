"""The client: ask for a check, then ask the signer to sign what was approved.

x402 calls us twice for each payment. First its "before payment" hook, where we ask for the check.
Then the scheme, which is the part that makes the signed payment. Ours has no wallet key. It sends
the approval token to the signer, which signs that one payment.

If Tillkeeper cannot be reached, nothing is paid. An owner can allow small payments to known payees
for that time. Then we send the signer the allowance that Tillkeeper gave us before.
"""

import asyncio
import hashlib
import json
import secrets
import time
from collections import deque
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Self

import httpx
from x402 import x402Client
from x402.http.clients.httpx import PaymentError, x402AsyncTransport
from x402.schemas import (
    PaymentAbortedError,
    PaymentCreationContext,
    PaymentRequired,
    PaymentRequirements,
    PaymentResponseContext,
)
from x402.schemas.errors import PaymentError as SchemaError

BASE_SEPOLIA = "eip155:84532"
TEST_USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
LONGEST_TEXT = 4000
_FROM_ALLOWANCE = (
    "Tillkeeper could not be reached, so this came from the owner's allowance for known payees."
)
NO_OFFER = "This seller has no offer that we can pay"
REMEMBER = 1000
"""How many unfinished payments to remember, so that a retry continues the same one."""
RENEW_ALLOWANCE = 600
"""Seconds between two requests for a fresh allowance."""


@dataclass(frozen=True)
class Decision:
    """What Tillkeeper answered."""

    decision: str
    """`allow`, `hold` or `block`."""
    decision_id: str
    reasons: tuple[str, ...]
    """Plain sentences, the most important first."""
    data: Mapping[str, Any] = field(repr=False)
    """The whole answer, but without the token."""
    token: str | None = field(default=None, repr=False)

    @classmethod
    def read(cls, data: Mapping[str, Any]) -> Self:
        """Read the answer of the API."""
        return cls(
            decision=data["decision"],
            decision_id=data["decision_id"],
            reasons=tuple(reason["text"] for reason in data["reasons"]),
            data={k: v for k, v in data.items() if k != "approval_token"},
            token=data.get("approval_token"),
        )


class CannotPay(PaymentAbortedError, PaymentError):
    """Nothing was paid."""

    def __init__(self, message: str, code: str | None = None) -> None:
        PaymentAbortedError.__init__(self, message)
        self.code = code


class NoAnswer(CannotPay):
    """Tillkeeper or the signer cannot be reached. Nobody said no."""


class PriceTooOld(CannotPay):
    """A person said yes, but it took a while. Ask the seller for the price again."""

    def __init__(self, approved: "_Approved") -> None:
        super().__init__("A person said yes, but the price may be old. Ask the seller again.")
        self._approved = approved


class PaymentStopped(CannotPay):
    """Tillkeeper did not allow the payment. See `decision` for the reasons."""

    def __init__(self, decision: Decision) -> None:
        super().__init__(f"{decision.decision}: {' '.join(decision.reasons)}")
        self.decision = decision


class PaymentBlocked(PaymentStopped):
    """The answer is no. Trying the same payment again will not help."""


class PaymentHeld(PaymentStopped):
    """A person must say yes first. Try the same request again later to go on with it."""


@dataclass(frozen=True)
class _About:
    """What the program says about the payments it makes in this block of code."""

    task: str | None = None
    payee_source: str = "unknown"
    retry_key: str | None = None
    quoted_amount: int | None = None


@dataclass(frozen=True, eq=False)
class _Request:
    """What we asked Tillkeeper about."""

    payment: Mapping[str, Any]
    retry_key: str

    def fits(self, payment: Mapping[str, Any]) -> bool:
        """Say if a new price is for the same order, and not higher."""
        changes = {"amount": None, "note": None}
        same = {**payment, **changes} == {**self.payment, **changes}
        return same and int(payment["amount"]) <= int(self.payment["amount"])


@dataclass
class _Approved:
    """A payment that may now be signed."""

    offer: str
    request: _Request
    decision: Decision | None = None
    """Empty while we have only the allowance."""


def _fingerprint(data: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _offer_of(requirements: PaymentRequirements) -> str:
    return _fingerprint(requirements.model_dump(mode="json"))


def _read(who: str, reply: httpx.Response) -> dict[str, Any]:
    """Read an answer from the API or the signer."""
    if reply.is_success:
        data: dict[str, Any] = reply.json() if reply.content else {}
        return data
    if reply.is_server_error:
        raise NoAnswer(f"{who} does not work right now: status {reply.status_code}")
    error = reply.json()["error"]
    message = " ".join([error["message"], error["next_step"], *error["fields"]])
    raise CannotPay(message, error["code"])


@contextmanager
def _nothing_paid_on_errors(who: str) -> Iterator[None]:
    """Turn every surprise into `CannotPay`."""
    try:
        yield
    except httpx.HTTPError as error:
        raise NoAnswer(f"{who} did not answer: {type(error).__name__}") from error
    except (ValueError, KeyError, TypeError) as error:
        raise CannotPay(f"{who} gave an answer we cannot read") from error


def _can_sign(_version: int, offers: list[Any]) -> list[Any]:
    """Keep the offers that our signer can sign: exact amounts, paid with a signed transfer."""
    return [
        offer
        for offer in offers
        if offer.scheme == "exact"
        and (getattr(offer, "extra", None) or {}).get("assetTransferMethod", "eip3009") == "eip3009"
    ]


class _Outside(httpx.AsyncBaseTransport):
    """Wraps the x402 part, to see what the program asked for and what it got.

    A seller may claim another address than the one we asked. And x402 does not tell us when a
    seller takes the payment and then fails.
    """

    def __init__(self, keeper: "Tillkeeper", inner: httpx.AsyncBaseTransport) -> None:
        self._keeper, self._inner = keeper, inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self._keeper._unreported.set(None)
        mark = self._keeper._address.set(str(request.url))
        patient = self._keeper._can_ask_again.set(True)
        try:
            try:
                response = await self._inner.handle_async_request(request)
            except PriceTooOld as late:
                with self._keeper._after(late):
                    response = await self._inner.handle_async_request(request)
        except CannotPay:
            raise
        except PaymentError as error:
            raise CannotPay(NO_OFFER) from error
        finally:
            self._keeper._address.reset(mark)
            self._keeper._can_ask_again.reset(patient)
        if response.is_error:
            await self._keeper._report_once("not_delivered")
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


class Tillkeeper:
    """Connects an agent to Tillkeeper."""

    def __init__(
        self,
        url: str,
        key: str,
        signer_url: str,
        *,
        wait_for_person: timedelta = timedelta(0),
        http: httpx.AsyncClient | None = None,
        signer_http: httpx.Client | None = None,
    ) -> None:
        """Set up the connection.

        `wait_for_person` is how long to wait when a payment is held. By default we do not wait,
        and raise `PaymentHeld`.
        """
        self._url = url.rstrip("/")
        self._signer_url = signer_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {key}"}
        self._wait = wait_for_person
        self._http = http or httpx.AsyncClient(timeout=10)
        self._signer_http = signer_http or httpx.Client(timeout=10)
        self._me: dict[str, str] | None = None
        self._unfinished: deque[_Request] = deque(maxlen=REMEMBER)
        self._doubtful: set[str] = set()
        """Payees for which the last answer was not a yes. The allowance is not for them."""
        self._allowance: str | None = None
        self._renew_at = 0.0
        self._about: ContextVar[_About] = ContextVar("about", default=_About())  # noqa: B039
        self._address: ContextVar[str | None] = ContextVar("address", default=None)
        self._approved: ContextVar[_Approved | None] = ContextVar("approved", default=None)
        self._unreported: ContextVar[_Approved | None] = ContextVar("unreported", default=None)
        self._can_ask_again: ContextVar[bool] = ContextVar("can_ask_again", default=False)
        self._late: ContextVar[_Approved | None] = ContextVar("late", default=None)

    async def aclose(self) -> None:
        """Close the connections."""
        await self._http.aclose()
        self._signer_http.close()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    # Ways to use it.

    def httpx(self, transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
        """Return an HTTP client that pays when a seller asks for it and Tillkeeper allows it."""
        client = self.attach(x402Client())
        # x402 has its own limit of 1 dollar for each payment. Here the owner's policy decides.
        client.set_spend_controls(False)
        paying = x402AsyncTransport(client, transport)
        return httpx.AsyncClient(transport=_Outside(self, paying), timeout=60)

    def attach(self, client: x402Client, network: str = BASE_SEPOLIA) -> x402Client:
        """Add the check to an x402 client that you already have."""
        client.register(network, _SignedByTillkeeper(self))
        client.register_policy(_can_sign)
        client.on_before_payment_creation(self._before_payment)
        client.on_payment_response(self._after_payment)
        return client

    @contextmanager
    def about(
        self,
        *,
        task: str | None = None,
        payee_source: str = "unknown",
        retry_key: str | None = None,
        quoted_amount: int | None = None,
    ) -> Iterator[None]:
        """Say what the payments inside this block are for.

        `task` is what the human asked for. `payee_source` is `user`, `known_list`, `tool_result`,
        `web_page` or `unknown`. With your own `retry_key`, one payment is made at most once, even
        if your program restarts. `quoted_amount` is the price that the agent expects, in the
        smallest unit of the token. If the owner's policy has a limit for it, a much higher price
        waits for a person.
        """
        mark = self._about.set(_About(task, payee_source, retry_key, quoted_amount))
        try:
            yield
        finally:
            self._about.reset(mark)

    async def pay(
        self,
        required: PaymentRequired,
        address: str,
        *,
        can_ask_again: bool = False,
        after: PriceTooOld | None = None,
    ) -> tuple[dict[str, Any], str]:
        """Check and sign one payment, for a seller that does not ask for it over plain HTTP.

        `address` says where the price came from. Returns the signed payment and the decision ID.
        With `can_ask_again`, we raise `PriceTooOld` if we had to wait for a person. Then get the
        price again, and call this again with that error as `after`.
        """
        client = self.attach(x402Client())
        client.set_spend_controls(False)
        mark = self._address.set(address)
        patient = self._can_ask_again.set(can_ask_again)
        try:
            with self._after(after):
                payment = await client.create_payment_payload(required)
        except CannotPay:
            raise
        except SchemaError as error:
            raise CannotPay(NO_OFFER) from error
        finally:
            self._address.reset(mark)
            self._can_ask_again.reset(patient)
        approved = self._unreported.get()
        self._unreported.set(None)
        if approved is None or approved.decision is None:
            raise CannotPay("This payment was not checked")
        signed = payment.model_dump(mode="json", by_alias=True, exclude_none=True)
        return signed, approved.decision.decision_id

    @contextmanager
    def _after(self, late: PriceTooOld | None) -> Iterator[None]:
        """A person said yes, and now we have a fresh price."""
        if late is None:
            yield
            return
        mark = self._late.set(late._approved)
        patient = self._can_ask_again.set(False)  # Once is enough.
        try:
            yield
        finally:
            self._can_ask_again.reset(patient)
            self._late.reset(mark)

    # Calls to the API.

    async def budget(self) -> dict[str, Any]:
        """See what this agent may still spend."""
        return await self._call("GET", "/v1/budget")

    async def report(self, decision_id: str, outcome: str) -> None:
        """Say what happened after a payment, such as `delivered` or `not_delivered`."""
        await self._call("POST", f"/v1/decisions/{decision_id}/outcome", {"outcome": outcome})

    async def report_quietly(self, decision_id: str, outcome: str) -> None:
        """Report how a payment went. It is already made, so a failed report changes nothing."""
        with suppress(CannotPay):
            await self.report(decision_id, outcome)

    async def check(self, **payment: Any) -> Decision:
        """Ask for a check of one payment. The hook does this for you."""
        if self._me is None:
            self._me = await self._call("GET", "/v1/me")
        body = self._me | {k: v for k, v in payment.items() if v is not None}
        with _nothing_paid_on_errors("Tillkeeper"):
            decision = Decision.read(await self._call("POST", "/v1/checks", body))
        await self._renew_allowance()
        return decision

    async def _renew_allowance(self) -> None:
        """Get a fresh allowance now and then, while Tillkeeper can be reached."""
        if time.monotonic() < self._renew_at:
            return
        self._renew_at = time.monotonic() + RENEW_ALLOWANCE
        with suppress(CannotPay):
            self._allowance = (await self._call("GET", "/v1/allowance")).get("allowance")

    async def _call(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        with _nothing_paid_on_errors("Tillkeeper"):
            url = self._url + path
            return _read(
                "Tillkeeper",
                await self._http.request(method, url, json=body, headers=self._headers),
            )

    # What x402 calls.

    async def _before_payment(self, context: PaymentCreationContext) -> None:
        """Ask for the check. Raise an error unless the answer is yes."""
        self._approved.set(None)
        offer, required = context.selected_requirements, context.payment_required
        if not isinstance(offer, PaymentRequirements) or not isinstance(required, PaymentRequired):
            raise CannotPay("This seller uses an old version of x402, which we do not support")
        about = self._about.get()
        seller_says = required.resource
        resource = self._address.get() or (seller_says.url if seller_says else None)
        note = seller_says.description if seller_says else None
        payment = {
            "payee": offer.pay_to,
            "amount": offer.amount,
            "asset": offer.asset,
            "network": offer.network,
            "resource": resource,
            "task": about.task[:LONGEST_TEXT] if about.task else None,
            "payee_source": about.payee_source,
            "quoted_amount": None if about.quoted_amount is None else str(about.quoted_amount),
            "note": note[:LONGEST_TEXT] if note else None,
        }
        late = self._late.get()
        if late is not None and late.request.fits(payment):
            approved = replace(late, offer=_offer_of(offer))
        else:
            retry_key = about.retry_key or self._take_unfinished(payment) or secrets.token_hex(16)
            approved = _Approved(_offer_of(offer), _Request(payment, retry_key))
            await self._get_approval(approved)
        self._approved.set(approved)
        self._unreported.set(approved)

    async def _get_approval(self, approved: _Approved) -> None:
        """Ask for the check. If Tillkeeper cannot be reached, there may still be the allowance."""
        request, payee = approved.request, approved.request.payment["payee"].lower()
        try:
            first = await self.check(retry_key=request.retry_key, **request.payment)
            self._doubtful.add(payee)
            decision = await self._wait_for_answer(first)
            if decision.decision == "hold":
                raise PaymentHeld(decision)
            if decision.decision != "allow" or not decision.token:
                raise PaymentBlocked(decision)
            self._doubtful.discard(payee)
            approved.decision = decision
            if first.decision == "hold" and self._can_ask_again.get():
                raise PriceTooOld(approved)
        except (PaymentBlocked, PriceTooOld):
            raise
        except CannotPay as error:
            allowed = self._allowance is not None and payee not in self._doubtful
            if not isinstance(error, NoAnswer) or not allowed:
                self._unfinished.append(request)
                raise

    async def _wait_for_answer(self, decision: Decision) -> Decision:
        """Wait for a person, for as long as the program allows."""
        end = time.monotonic() + self._wait.total_seconds()
        while decision.decision == "hold" and (left := end - time.monotonic()) > 0:
            with _nothing_paid_on_errors("Tillkeeper"):
                again = datetime.fromisoformat(decision.data["next_step"]["check_again_at"])
                pause = (again - datetime.now(again.tzinfo)).total_seconds()
                await asyncio.sleep(min(max(pause, 1), left))
                path = f"/v1/decisions/{decision.decision_id}"
                decision = Decision.read(await self._call("GET", path))
        return decision

    def _take_unfinished(self, payment: Mapping[str, Any]) -> str | None:
        """Take the key of an earlier try. Two orders at the same time never get the same key."""
        for request in self._unfinished:
            if request.payment == payment:
                self._unfinished.remove(request)
                return request.retry_key
        return None

    def _sign(self, offer: PaymentRequirements) -> dict[str, Any]:
        """Ask the signer to sign what was approved. This runs in its own thread."""
        approved = self._approved.get()
        if approved is None or approved.offer != _offer_of(offer):
            raise CannotPay("This payment was not checked")
        payment = {
            "network": offer.network,
            "asset": offer.asset,
            "payee": offer.pay_to,
            "amount": offer.amount,
            "resource": approved.request.payment["resource"],
            "max_timeout_seconds": offer.max_timeout_seconds,
            "retry_key": approved.request.retry_key,
        }
        if approved.decision is not None:
            return self._ask_signer({"token": approved.decision.token, "payment": payment})
        try:
            signed = self._ask_signer({"allowance": self._allowance, "payment": payment})
        except CannotPay:
            self._unfinished.append(approved.request)
            raise
        with _nothing_paid_on_errors("The signer"):
            nonce = signed["authorization"]["nonce"]
        approved.decision = Decision(
            "allow", f"dec_{nonce[2:26]}", (_FROM_ALLOWANCE,), {"scored_by": "allowance"}
        )
        return signed

    def _ask_signer(self, body: dict[str, Any]) -> dict[str, Any]:
        with _nothing_paid_on_errors("The signer"):
            return _read(
                "The signer", self._signer_http.post(f"{self._signer_url}/sign", json=body)
            )

    async def _after_payment(self, context: PaymentResponseContext) -> None:
        """Report what the seller's receipt says."""
        settled = context.settle_response
        await self._report_once("delivered" if settled and settled.success else "payment_failed")

    async def _report_once(self, outcome: str) -> None:
        """Report a payment that was not reported yet."""
        approved = self._unreported.get()
        self._unreported.set(None)
        if approved is not None and approved.decision is not None:
            await self.report_quietly(approved.decision.decision_id, outcome)


class _SignedByTillkeeper:
    """The x402 "exact" scheme, with the signer service in place of a wallet key."""

    scheme = "exact"

    def __init__(self, keeper: Tillkeeper) -> None:
        self._keeper = keeper

    @staticmethod
    def find_default_asset(asset: str, network: str) -> dict[str, Any] | None:
        """Tell x402 which token this is, so that its own spending limits work too."""
        known = network == BASE_SEPOLIA and asset.lower() == TEST_USDC.lower()
        return {"asset": TEST_USDC, "decimals": 6, "symbol": "USDC"} if known else None

    def create_payment_payload(self, requirements: PaymentRequirements) -> dict[str, Any]:
        """Return the signed payment."""
        return self._keeper._sign(requirements)
