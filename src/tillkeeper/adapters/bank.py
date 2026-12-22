"""Read a file of bank payments: an ISO 20022 "customer credit transfer initiation".

Banks call it pain.001. A company sends such a file to its bank to pay many accounts at once. We
read the parts that say who gets how much. The structure follows two guides of banks for version
pain.001.001.09, see docs/sources.md.

A file that does not add up is refused as a whole. So is a file with a document type, because XML
can use that to load other files or to grow without end.
"""

import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as Xml

from tillkeeper.adapters import CannotRead, Fields
from tillkeeper.contracts import find_asset

LARGEST_FILE = 20_000_000
"""In bytes. A payment takes about 1,000, so this is room for about 20,000 of them."""
LONGEST_TEXT = 4000
_NAMESPACE = re.compile(r"\{urn:iso:std:iso:20022:tech:xsd:pain\.001\.001\.\d{2}\}")
_AMOUNT = re.compile(r"\d{1,18}(\.\d{1,5})?")
_IBAN = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}")


@dataclass(frozen=True)
class BankPayment:
    """One payment of a file."""

    place: str
    """Where it is in the file, for a person who looks for it."""
    fields: Fields


def is_iban(text: str) -> bool:
    """Check the form and the two check digits of an international bank account number.

    Move the first four characters to the end, turn letters into numbers from 10 to 35, and divide
    by 97. The rest must be 1.
    """
    if not _IBAN.fullmatch(text):
        return False
    return int("".join(str(int(c, 36)) for c in text[4:] + text[:4])) % 97 == 1


class _Part:
    """One element of the file, with its children by name."""

    def __init__(self, element: Xml.Element, space: str, name: str) -> None:
        self._element, self._space, self.name = element, space, name

    def find(self, path: str) -> "_Part | None":
        found = self._element.find("/".join(self._space + step for step in path.split("/")))
        return None if found is None else _Part(found, self._space, f"{self.name}/{path}")

    def all(self, tag: str) -> Iterator["_Part"]:
        for number, found in enumerate(self._element.findall(self._space + tag), 1):
            yield _Part(found, self._space, f"{self.name}/{tag}[{number}]")

    def text(self, path: str = "") -> str | None:
        part = self.find(path) if path else self
        return (part._element.text or "").strip() or None if part else None

    def needed(self, path: str) -> str:
        if (found := self.text(path)) is None:
            raise CannotRead(f"{self.name}/{path}: is missing")
        return found

    def attribute(self, name: str) -> str:
        return self._element.get(name, "")


class _NoDocumentType(Xml.TreeBuilder):
    """Stops at a document type, before anything in it is read."""

    def doctype(self, name: str, public_id: str | None, address: str | None) -> None:
        """Refuse the file. The parser calls this."""
        raise CannotRead("the file has a document type, which no bank file needs")


def _root(data: bytes) -> _Part:
    if len(data) > LARGEST_FILE:
        raise CannotRead(f"the file is larger than {LARGEST_FILE:,} bytes")
    parser = Xml.XMLParser(target=_NoDocumentType())  # noqa: S314 - see the class above
    try:
        parser.feed(data)
        top: Xml.Element = parser.close()
    except Xml.ParseError as error:
        raise CannotRead(f"this is not valid XML: {error}") from error
    space = _NAMESPACE.match(top.tag)
    if space is None or top.tag != f"{space.group()}Document":
        raise CannotRead("this is not a pain.001 file")
    found = _Part(top, space.group(), "Document").find("CstmrCdtTrfInitn")
    if found is None:
        raise CannotRead("Document/CstmrCdtTrfInitn: is missing")
    found.name = "CstmrCdtTrfInitn"
    return found


def _decimal(text: str, place: str) -> Decimal:
    if not _AMOUNT.fullmatch(text):
        raise CannotRead(f"{place}: is not an amount")
    try:
        return Decimal(text)
    except InvalidOperation as error:  # pragma: no cover - the pattern leaves nothing to fail
        raise CannotRead(f"{place}: is not an amount") from error


def _account(payment: _Part) -> str:
    """Return who gets the money: the account number, never the name."""
    iban = payment.text("CdtrAcct/Id/IBAN")
    if iban is not None:
        iban = "".join(iban.split()).upper()
        if not is_iban(iban):
            raise CannotRead(f"{payment.name}/CdtrAcct/Id/IBAN: the check digits are wrong")
        return iban
    number = "".join(payment.needed("CdtrAcct/Id/Othr/Id").split())
    # Another bank can use the same number for another person.
    bank = payment.text("CdtrAgt/FinInstnId/BICFI") or payment.text(
        "CdtrAgt/FinInstnId/ClrSysMmbId/MmbId"
    )
    if bank is None:
        raise CannotRead(f"{payment.name}/CdtrAgt: name the bank of an account without an IBAN")
    return f"{''.join(bank.split()).upper()}/{number}"


def _read(payment: _Part, group: tuple[str, str], number: int) -> tuple[Decimal, Fields]:
    money = payment.find("Amt/InstdAmt")
    if money is None:
        raise CannotRead(f"{payment.name}/Amt/InstdAmt: is missing")
    amount, currency = _decimal(money.text() or "", money.name), money.attribute("Ccy")
    asset = find_asset("bank", currency)
    if asset is None:
        raise CannotRead(f"{money.name}: we do not know the currency {currency[:10]!r}")
    units = amount.scaleb(asset.decimals)
    if units != units.to_integral_value() or units <= 0:
        raise CannotRead(f"{money.name}: is not a whole number of the smallest unit")
    same = (*group, str(number), payment.needed("PmtId/EndToEndId"))
    fields: Fields = {
        # The same file always gives the same keys. So nothing is counted twice if it is sent again,
        # and a changed payment under an old number is refused.
        "retry_key": "bank-" + hashlib.sha256("\n".join(same).encode()).hexdigest()[:40],
        "payee": _account(payment),
        "amount": str(int(units)),
        "asset": currency,
        "network": "bank",
    }
    if name := payment.text("Cdtr/Nm"):
        fields["payee_name"] = name[:LONGEST_TEXT]
    info = payment.find("RmtInf")
    notes = [text for line in info.all("Ustrd") if (text := line.text())] if info else []
    if notes:
        fields["note"] = " ".join(notes)[:LONGEST_TEXT]
    return amount, fields


def _add_up(part: _Part, count: int, total: Decimal, *, must: bool) -> None:
    """Compare what the file says about itself with what is in it."""
    said = part.needed("NbOfTxs") if must else part.text("NbOfTxs")
    if said is not None and said != str(count):
        raise CannotRead(f"{part.name}/NbOfTxs: says {said[:15]}, but there are {count} payments")
    summed = part.text("CtrlSum")
    if summed is not None and _decimal(summed, f"{part.name}/CtrlSum") != total:
        raise CannotRead(f"{part.name}/CtrlSum: does not match the sum of the payments")


def read_file(data: bytes) -> list[BankPayment]:
    """Return every payment of a file, in order. Any mistake refuses the whole file."""
    top = _root(data)
    head = top.find("GrpHdr")
    if head is None:
        raise CannotRead("GrpHdr: is missing")
    message, found = head.needed("MsgId"), list[BankPayment]()
    all_money = Decimal(0)
    for batch in top.all("PmtInf"):
        money, before = Decimal(0), len(found)
        name = batch.needed("PmtInfId")
        if (method := batch.needed("PmtMtd")) != "TRF":
            raise CannotRead(f"{batch.name}/PmtMtd: must be TRF, not {method[:10]}")
        for number, payment in enumerate(batch.all("CdtTrfTxInf"), 1):
            amount, fields = _read(payment, (message, name), number)
            money += amount
            found.append(BankPayment(payment.name, fields))
        _add_up(batch, len(found) - before, money, must=False)
        all_money += money
    if not found:
        raise CannotRead("there are no payments in this file")
    _add_up(head, len(found), all_money, must=True)
    return found
