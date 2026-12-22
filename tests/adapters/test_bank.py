"""A file of bank payments is read exactly, or refused as a whole."""

from collections.abc import Callable
from pathlib import Path

import pytest

from tillkeeper.adapters import CannotRead
from tillkeeper.adapters.bank import is_iban, read_file

SPACE = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"
# Made-up account numbers with correct check digits.
FIRST, SECOND = "DE17123456780000000001", "GB33BUKB20201555555555"


def one(
    amount: str = "12.50",
    currency: str = "EUR",
    account: str = f"<IBAN>{FIRST}</IBAN>",
    name: str = "Paper &amp; Pens",
    end: str = "INV-1",
    more: str = "",
) -> str:
    """Write one payment."""
    return f"""<CdtTrfTxInf>
      <PmtId><EndToEndId>{end}</EndToEndId></PmtId>
      <Amt><InstdAmt Ccy="{currency}">{amount}</InstdAmt></Amt>
      {more}<Cdtr><Nm>{name}</Nm></Cdtr><CdtrAcct><Id>{account}</Id></CdtrAcct>
      <RmtInf><Ustrd>Invoice 1</Ustrd><Ustrd>of May</Ustrd></RmtInf>
    </CdtTrfTxInf>"""


def file(*payments: str, count: int | str = 1, total: str | None = "12.50", top: str = "") -> bytes:
    """Write a whole file with one batch."""
    total_line = f"<CtrlSum>{total}</CtrlSum>" if total is not None else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>{top}
<Document xmlns="{SPACE}"><CstmrCdtTrfInitn>
  <GrpHdr><MsgId>MSG-1</MsgId><NbOfTxs>{count}</NbOfTxs>{total_line}</GrpHdr>
  <PmtInf><PmtInfId>BATCH-1</PmtInfId><PmtMtd>TRF</PmtMtd>{"".join(payments)}</PmtInf>
</CstmrCdtTrfInitn></Document>""".encode()


def test_a_file_becomes_payments() -> None:
    payments = read_file(
        file(one(), one("3", "USD", f"<IBAN>{SECOND}</IBAN>", end="INV-2"), count=2, total="15.5")
    )
    assert [p.place for p in payments] == [
        "CstmrCdtTrfInitn/PmtInf[1]/CdtTrfTxInf[1]",
        "CstmrCdtTrfInitn/PmtInf[1]/CdtTrfTxInf[2]",
    ]
    first, second = (p.fields for p in payments)
    assert first["payee"] == FIRST
    assert (first["amount"], first["asset"], first["network"]) == ("1250", "EUR", "bank")
    assert first["payee_name"] == "Paper & Pens"
    assert first["note"] == "Invoice 1 of May"
    assert second["amount"] == "300"


def test_the_example_can_be_read() -> None:
    example = Path(__file__).parents[2] / "examples/bank-payments.xml"
    amounts = [p.fields["amount"] for p in read_file(example.read_bytes())]
    assert amounts == ["1250", "10000"]


def test_the_same_file_gives_the_same_retry_keys() -> None:
    once, twice = (read_file(file(one()))[0].fields["retry_key"] for _ in range(2))
    assert once == twice
    changed = read_file(file(one("99"), total="99"))[0].fields
    # The number of the payment is the same, but not the amount. The service will refuse this.
    assert changed["retry_key"] == once
    other = read_file(file(one(end="INV-9")))[0].fields["retry_key"]
    assert other != once


def test_money_without_cents() -> None:
    assert read_file(file(one("500", "JPY"), total=None))[0].fields["amount"] == "500"
    with pytest.raises(CannotRead, match="smallest unit"):
        read_file(file(one("500.5", "JPY"), total=None))


def test_an_account_without_an_iban_needs_its_bank() -> None:
    number = "<Othr><Id>12 34 56</Id></Othr>"
    bank = "<CdtrAgt><FinInstnId><BICFI>ABCDEFGH</BICFI></FinInstnId></CdtrAgt>"
    found = read_file(file(one(account=number, more=bank)))[0].fields
    assert found["payee"] == "ABCDEFGH/123456"
    with pytest.raises(CannotRead, match="name the bank"):
        read_file(file(one(account=number)))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda: file(one(), count=2), "NbOfTxs"),
        (lambda: file(one(), total="12.51"), "CtrlSum"),
        (lambda: file(count=0, total=None), "no payments"),
        (lambda: file(one("0"), total=None), "smallest unit"),
        (lambda: file(one("-5"), total=None), "not an amount"),
        (lambda: file(one("1e3"), total=None), "not an amount"),
        (lambda: file(one("1.005"), total=None), "smallest unit"),
        (lambda: file(one("12,50"), total=None), "not an amount"),
        (lambda: file(one(currency="XXX"), total=None), "currency"),
        (lambda: file(one(account="<IBAN>DE99123456780000000001</IBAN>")), "check digits"),
        (lambda: file(one(account="")), "is missing"),
        (lambda: file(one(end="")), "EndToEndId"),
        (lambda: file(one()).replace(b">TRF<", b">CHK<"), "PmtMtd"),
        (lambda: file(one()).replace(b"pain.001", b"pain.008"), "not a pain.001"),
        (lambda: b"<Document/>", "not a pain.001"),
        (lambda: b"no xml", "not valid XML"),
        (lambda: b"", "not valid XML"),
        (lambda: file(one())[:-20], "not valid XML"),
    ],
)
def test_a_file_with_a_mistake_is_refused(change: Callable[[], bytes], message: str) -> None:
    with pytest.raises(CannotRead, match=message):
        read_file(change())


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_a_document_type_is_refused(encoding: str) -> None:
    """With one, a file could load other files, or grow until the machine has no memory left."""
    bomb = '<!DOCTYPE d [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
    text = file(one(name="&b;"), top=bomb).decode().replace("UTF-8", encoding)
    with pytest.raises(CannotRead, match="document type"):
        read_file(text.encode(encoding))


def test_iban_check_digits() -> None:
    assert is_iban(FIRST)
    assert is_iban(SECOND)
    for wrong in (
        FIRST[:-1] + "2",
        FIRST[:-1],
        "",
        "1234",
        FIRST.lower(),
        "DE9912345678000000000é",
    ):
        assert not is_iban(wrong)
