"""Check an AP2 payment mandate: a signed document that says what an agent may pay for.

AP2 (Agent Payments Protocol) version 0.2 has two kinds. In an open mandate a person sets the
limits, and names the key of their agent. In a closed mandate somebody signs one exact payment. The
agent sends both, as a chain: each part is signed with the key that the part before it names.

The parts are SD-JWTs. An SD-JWT is a signed list of claims in which some claims are replaced by
their hash. Whoever shows it can add the claims that belong to those hashes, or leave them out.

For us a mandate can only stop a payment. A good one never makes anything else less strict. So if
AP2 leaves something open, we take the stricter meaning. docs/other-payments.md lists these places.
"""

import hashlib
import json
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ec import ECDSA, EllipticCurvePublicKey
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.hashes import SHA256

from tillkeeper.adapters import CannotRead
from tillkeeper.contracts import PaymentRequest, find_asset
from tillkeeper.contracts.keys import from_base64url, p256_key, to_base64url
from tillkeeper.contracts.policy import MandateKey

CLOSED = frozenset({"mandate.payment", "mandate.payment.1"})
OPEN = "mandate.payment.open.1"
MIDDLE_TYPES = frozenset({"kb-sd-jwt+kb", "kb+sd-jwt+kb"})
"""The drafts of the format changed this name. Both mean that another part follows."""
LAST_TYPES = MIDDLE_TYPES | {"kb+sd-jwt"}
MOST_PARTS = 5
CLOCK_ERROR = timedelta(minutes=1)
_OWN = frozenset({"vct", "constraints", "cnf", "iat", "exp", "nbf", "iss"})
"""Claims of an open mandate that say something about itself, not about the payment."""
DAYS_BETWEEN: Mapping[str, int] = {
    "ON_DEMAND": 0,
    "DAILY": 1,
    "WEEKLY": 7,
    "BIWEEKLY": 14,
    "MONTHLY": 28,
    "QUARTERLY": 89,
    "ANNUALLY": 365,
}
"""The fewest days between two payments: the shortest month, quarter and year."""


class NotValid(CannotRead):
    """Nobody that the owner trusts has signed this, or it has expired."""


class DoesNotFit(CannotRead):
    """The mandate is real, but it is for another payment."""


@dataclass(frozen=True)
class Budget:
    """A limit for everything that is paid with one open mandate."""

    of: str
    """The fingerprint of the open mandate."""
    most: Decimal | None = None
    """In the currency of the payment."""
    times: int | None = None
    days_between: int = 0


@dataclass(frozen=True)
class Mandate:
    """A mandate that is real and fits the payment."""

    fingerprints: tuple[str, ...]
    """One for each part. The last one is for the closed mandate, which counts for one payment."""
    amount: Decimal
    budgets: tuple[Budget, ...]
    """Limits that need a look at what was paid before."""


@dataclass(frozen=True)
class Used:
    """What was paid before with one open mandate."""

    amount: Decimal = Decimal(0)
    times: int = 0
    last: date | None = None


def _decode(text: str) -> bytes:
    try:
        return from_base64url(text)
    except ValueError as error:
        raise NotValid("the mandate cannot be read") from error


def _hash(text: str) -> str:
    return to_base64url(hashlib.sha256(text.encode()).digest())


def _no_doubles(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise NotValid("the mandate has a claim twice")
    return found


def _json(text: str) -> Any:
    try:
        return json.loads(_decode(text), object_pairs_hook=_no_doubles, parse_float=Decimal)
    except NotValid:
        raise
    except (ValueError, RecursionError) as error:
        raise NotValid("the mandate cannot be read") from error


@dataclass(frozen=True)
class _Part:
    """One signed part of the chain."""

    text: str
    """The part as it was sent, without the last "~"."""

    @property
    def jwt(self) -> str:
        return self.text.partition("~")[0]

    @property
    def fingerprint(self) -> str:
        """Name this part. The signature is left out, because one can be changed without the key."""
        return _hash(self.jwt.rpartition(".")[0])

    @property
    def header(self) -> Mapping[str, Any]:
        found = _json(self.jwt.partition(".")[0])
        if not isinstance(found, dict) or "crit" in found:
            raise NotValid("the mandate has a header that we do not understand")
        return found

    def payload(self, key: EllipticCurvePublicKey) -> dict[str, Any]:
        """Check the signature, and only then read what was signed."""
        pieces = self.jwt.split(".")
        # Other methods are refused. One that uses a shared secret, or none, could be forged.
        if len(pieces) != 3 or self.header.get("alg") != "ES256":
            raise NotValid("the mandate is not signed with ES256")
        raw = _decode(pieces[2])
        if len(raw) != 64:
            raise NotValid("the signature on the mandate is wrong")
        signature = encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:]))
        try:
            key.verify(signature, ".".join(pieces[:2]).encode(), ECDSA(SHA256()))
        except InvalidSignature as error:
            raise NotValid("the signature on the mandate is wrong") from error
        found = _json(pieces[1])
        if not isinstance(found, dict) or found.get("_sd_alg", "sha-256") != "sha-256":
            raise NotValid("the mandate cannot be read")
        return found

    def opened(self, payload: Mapping[str, Any]) -> tuple[dict[str, Any], bool]:
        """Put the shown claims where their hashes are. Also says if something was left out."""
        shown = {_hash(text): _json(text) for text in self.text.split("~")[1:]}
        if len(shown) != self.text.count("~"):
            raise NotValid("the mandate shows a claim twice")
        opener = _Opener(shown)
        found = opener.object({k: v for k, v in payload.items() if k != "_sd_alg"})
        if shown:
            raise NotValid("the mandate shows a claim that nobody signed")
        return found, opener.hides


class _Opener:
    """Replaces hashes by the claims that belong to them. Each claim is used once."""

    MAY_HIDE = frozenset({"allowed", "delegate_payload"})
    """Lists that say what is allowed. A missing entry makes them stricter."""

    def __init__(self, shown: dict[str, Any]) -> None:
        self._shown = shown
        self.hides = False
        """Something is missing that could be a limit."""

    def _open(self, value: Any, name: str = "") -> Any:
        if isinstance(value, dict):
            return self.object(value)
        return list(self._items(value, name)) if isinstance(value, list) else value

    def _take(self, fingerprint: object, length: int) -> list[Any] | None:
        claim = self._shown.pop(fingerprint, None) if isinstance(fingerprint, str) else None
        if claim is not None and (not isinstance(claim, list) or len(claim) != length):
            raise NotValid("the mandate cannot be read")
        return claim

    def object(self, value: Mapping[str, Any]) -> dict[str, Any]:
        """Open an object, and everything in it."""
        found = {k: self._open(v, k) for k, v in value.items() if k != "_sd"}
        hashes = value.get("_sd", [])
        if not isinstance(hashes, list) or "..." in value:
            raise NotValid("the mandate cannot be read")
        for one in hashes:
            if (claim := self._take(one, 3)) is None:
                self.hides = True
                continue
            _, name, inside = claim
            if not isinstance(name, str) or name in found or name in ("_sd", "..."):
                raise NotValid("the mandate has a claim twice")
            found[name] = self._open(inside, name)
        return found

    def _items(self, values: list[Any], name: str) -> Iterator[Any]:
        for value in values:
            if not isinstance(value, dict) or set(value) != {"..."}:
                yield self._open(value)
            elif (claim := self._take(value["..."], 2)) is not None:
                yield self._open(claim[1])
            elif name not in self.MAY_HIDE:
                self.hides = True


def _trusted(part: _Part, keys: Collection[MandateKey]) -> tuple[dict[str, Any], bool]:
    """Read the first part. One of the owner's trusted keys must have signed it."""
    name = part.header.get("kid")
    for key in keys:
        if name is not None and name != key.kid:
            continue
        try:
            return part.opened(part.payload(p256_key(key.x, key.y)))
        except NotValid:
            if name is not None:
                raise
    raise NotValid("the mandate is not signed with a key that the owner trusts")


def _follows(
    part: _Part, before: _Part, claims: Mapping[str, Any], *, last: bool
) -> tuple[dict[str, Any], bool]:
    """Read a later part. The key that the part before it names must have signed it."""
    kind = part.header.get("typ")
    if kind not in (LAST_TYPES if last else MIDDLE_TYPES):
        raise NotValid("the parts of the mandate do not belong together")
    holder = claims.get("cnf")
    jwk = holder.get("jwk") if isinstance(holder, dict) else None
    if not isinstance(jwk, dict) or (jwk.get("kty"), jwk.get("crv")) != ("EC", "P-256"):
        raise NotValid("the mandate has no usable key")
    try:
        key = p256_key(str(jwk.get("x")), str(jwk.get("y")))
    except ValueError as error:
        raise NotValid("the mandate has no usable key") from error
    payload = part.payload(key)
    if "sd_hash" in payload:
        fits = payload["sd_hash"] == _hash(before.text + "~")
    else:
        fits = payload.get("issuer_jwt_hash") == _hash(before.jwt)
    if not fits:
        raise NotValid("the parts of the mandate do not belong together")
    opened, hides = part.opened(payload)
    choices = opened.get("delegate_payload")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise NotValid("the mandate must show exactly one payment")
    found: dict[str, Any] = choices[0]
    # The signature has its own time. It counts if the claims have none.
    return {**{k: payload[k] for k in ("iat", "exp", "nbf") if k in payload}, **found}, hides


def _check_time(claims: Mapping[str, Any], now: datetime) -> None:
    for name, sign in (("exp", 1), ("nbf", -1), ("iat", -1)):
        value = claims.get(name)
        if value is None:
            continue
        if type(value) is not int:
            raise NotValid("the mandate has a time that we cannot read")
        # `exp` must lie ahead of us. The other two must not, but clocks differ a little.
        allowed = CLOCK_ERROR.total_seconds() if sign < 0 else 0
        if sign * (value - now.timestamp()) + allowed <= 0:
            raise NotValid(
                "the mandate has expired" if sign > 0 else "the mandate is not valid yet"
            )


def read_parts(
    text: str, keys: Collection[MandateKey], now: datetime
) -> list[tuple[str, dict[str, Any]]]:
    """Check every signature. Returns the fingerprint and the claims of each part, closed last."""
    if not text.isascii() or not text.endswith("~"):
        raise NotValid("the mandate must end with ~, without a proof of who shows it")
    parts = [_Part(piece) for piece in text[:-1].split("~~")]
    if len(parts) > MOST_PARTS:
        raise NotValid("the mandate has too many parts")
    found: list[tuple[str, dict[str, Any]]] = []
    for part in parts:
        last = part is parts[-1]
        if not found:
            claims, hides = _trusted(part, keys)
        else:
            before = parts[len(found) - 1]
            claims, hides = _follows(part, before, found[-1][1], last=last)
        if not (claims.get("vct") in CLOSED if last else claims.get("vct") == OPEN):
            raise NotValid("the parts of the mandate are not in the right order")
        if hides and not last:
            raise NotValid("the mandate hides something that could be a limit")
        _check_time(claims, now)
        found.append((part.fingerprint, claims))
    return found


def check_mandate(
    text: str, keys: Collection[MandateKey], request: PaymentRequest, now: datetime
) -> Mandate:
    """Check a mandate and compare it with the payment. Raises `NotValid` or `DoesNotFit`."""
    parts = read_parts(text, keys, now)
    closed = parts[-1][1]
    amount = _fits(closed, request)
    budgets = []
    for fingerprint, claims in parts[:-1]:
        for name, value in claims.items():
            if name not in _OWN and closed.get(name) != value:
                raise DoesNotFit(f"{name}: is not what the person signed")
        limits = claims.get("constraints", [])
        if not isinstance(limits, list):
            raise NotValid("the mandate cannot be read")
        for limit in limits:
            budgets += _check_limit(limit, closed, amount, fingerprint, now)
    fingerprints = tuple(fingerprint for fingerprint, _ in parts)
    return Mandate(fingerprints, _in_currency(amount, closed), tuple(budgets))


def _minor(money: object) -> tuple[int, str]:
    """Return an amount in the smallest unit, and its currency."""
    amount = money.get("amount") if isinstance(money, dict) else None
    currency = money.get("currency") if isinstance(money, dict) else None
    if type(amount) is not int or amount <= 0 or not isinstance(currency, str):
        raise DoesNotFit("payment_amount: is not a whole number of the smallest unit")
    return amount, currency


def _in_currency(minor: int, closed: Mapping[str, Any]) -> Decimal:
    asset = find_asset("bank", closed["payment_amount"]["currency"])
    if asset is None:
        raise DoesNotFit("payment_amount: we do not know this currency")
    return asset.amount(minor)


def _fits(closed: Mapping[str, Any], request: PaymentRequest) -> int:
    """Compare the closed mandate with the payment: the same payee, amount and currency."""
    minor, currency = _minor(closed.get("payment_amount"))
    asset = find_asset(request.network, request.asset)
    if asset is None or asset.currency != currency:
        raise DoesNotFit("payment_amount: is in another currency")
    if _in_currency(minor, closed) != asset.amount(request.amount):
        raise DoesNotFit("payment_amount: is not the amount of this payment")
    payee = closed.get("payee")
    name = payee.get("id") if isinstance(payee, dict) else None
    if not isinstance(name, str):
        raise DoesNotFit("payee: has no ID")
    if (name.lower() if name.startswith("0x") else name) != request.payee:
        raise DoesNotFit("payee: is not the payee of this payment")
    return minor


def _check_limit(
    limit: object, closed: Mapping[str, Any], minor: int, of: str, now: datetime
) -> list[Budget]:
    """Hold the closed mandate against one limit of an open one."""
    kind = limit.get("type") if isinstance(limit, dict) else None
    if not isinstance(limit, dict):
        raise NotValid("the mandate cannot be read")
    match kind:
        case "payment.amount_range":
            least = limit.get("min", 0)
            fine = _same_currency(limit, closed) and _whole(least) <= minor <= _whole(
                limit.get("max")
            )
        case "payment.allowed_payees":
            fine = _among(closed.get("payee"), limit)
        case "payment.allowed_payment_instruments":
            fine = _among(closed.get("payment_instrument"), limit)
        case "payment.allowed_pisps":
            fine = _among(closed.get("pisp"), limit)
        case "payment.execution_date":
            fine = _day_fits(limit, closed.get("execution_date"), now)
        case "payment.budget":
            fine = _same_currency(limit, closed)
            most = _in_currency(_whole(limit.get("max")), closed)
            if fine:
                return [Budget(of, most=most)]
        case "payment.agent_recurrence":
            days, times = (
                DAYS_BETWEEN.get(str(limit.get("frequency"))),
                limit.get("max_occurrences"),
            )
            fine = days is not None and (times is None or type(times) is int)
            if fine and days is not None:
                return [Budget(of, times=times, days_between=days)]
        case "payment.reference":
            # It names the shopping basket, which nobody shows us. Whoever moves the money must
            # check it. We cannot, and it would never make our answer less strict.
            fine = True
        case _:
            fine = False  # AP2: a limit that you do not know counts as not kept.
    if not fine:
        raise DoesNotFit(f"{str(kind)[:60]}: is not kept")
    return []


def _whole(value: object) -> int:
    """Read an amount in the smallest unit. Some examples of AP2 have a decimal point here."""
    if type(value) is not int or value < 0:
        raise DoesNotFit("a limit is not a whole number of the smallest unit")
    return value


def _same_currency(limit: Mapping[str, Any], closed: Mapping[str, Any]) -> bool:
    return bool(limit.get("currency") == closed["payment_amount"]["currency"])


def _among(value: object, limit: Mapping[str, Any]) -> bool:
    allowed = limit.get("allowed")
    return value is not None and isinstance(allowed, list) and value in allowed


def _day_fits(limit: Mapping[str, Any], planned: object, now: datetime) -> bool:
    """Compare the day of the payment. Without one, it is made today."""
    try:
        day = _day(planned) if planned is not None else now.astimezone(UTC).date()
        first, last = (limit.get(name) for name in ("not_before", "not_after"))
        return (first is None or _day(first) <= day) and (last is None or day <= _day(last))
    except (TypeError, ValueError):
        return False


def _day(text: object) -> date:
    if not isinstance(text, str):
        raise TypeError("not a date")
    return datetime.fromisoformat(text).date()


def used_up(mandate: Mandate, used: Mapping[str, Used], today: date) -> bool:
    """Say if the mandate cannot be used again, because of what was paid with it before."""
    if used.get(mandate.fingerprints[-1], Used()).times:
        return True
    return any(_over(b, used.get(b.of, Used()), mandate.amount, today) for b in mandate.budgets)


def _over(budget: Budget, used: Used, amount: Decimal, today: date) -> bool:
    if budget.most is not None and used.amount + amount > budget.most:
        return True
    if budget.times is not None and used.times + 1 > budget.times:
        return True
    return used.last is not None and (today - used.last).days < budget.days_between
