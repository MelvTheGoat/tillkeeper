"""A person's own file is read exactly. What cannot be read is listed, never guessed."""

import io
import json
from datetime import UTC, datetime
from typing import Any

import polars as pl
import pytest

from tillkeeper.adapters import CannotRead
from tillkeeper.own_data import name_of, read_layout, read_own_data, rows_of

GOOD = {"at": "2026-05-01T10:00:00Z", "payee": "Paper Shop", "amount": "12.50", "currency": "USD"}


def read(*rows: dict[str, Any], mapping: str = "") -> Any:
    return read_own_data(rows, read_layout(mapping))


def test_a_row_becomes_a_payment() -> None:
    (row,) = read(GOOD).rows
    request = row.past.request
    assert (request.amount, request.asset, request.network) == (1250, "USD", "card")
    assert row.past.at == datetime(2026, 5, 1, 10, tzinfo=UTC)
    assert (row.payee, row.agent, row.bad) == ("Paper Shop", "agent", None)


def test_own_names_for_columns_and_values() -> None:
    mapping = """
        columns = { at = "created", payee = "to", amount = "cents", agent = "bot", bad = "state" }
        same = { currency = "EUR" }
        written = { amount = "smallest", time = "seconds", bad = ["Disputed"] }
    """
    row = {"created": 1_777_000_000, "to": "7", "cents": 999, "bot": "The Bot", "state": "disputed"}
    (found,) = read(row, mapping=mapping).rows
    assert (found.past.request.amount, found.past.request.asset) == (999, "EUR")
    assert found.past.at == datetime.fromtimestamp(1_777_000_000, UTC)
    assert (found.agent, found.bad) == ("The Bot", True)
    (found,) = read(row | {"state": "anything"}, mapping=mapping).rows
    assert found.bad is False


def test_tokens_keep_all_their_digits_and_any_kind_of_payee() -> None:
    token = GOOD | {"currency": "usdc", "amount": "0.000001"}
    address = "0x" + "Ab" * 20
    rows = read(token, token | {"payee": address}, token | {"payee": "id-12"}).rows
    assert {row.past.request.amount for row in rows} == {1}
    payees = [row.past.request.payee for row in rows]
    assert payees[1] == address.lower()
    assert len(set(payees)) == 3
    assert [row.payee for row in rows] == ["Paper Shop", address, "id-12"]


def test_rows_are_sorted_by_time_and_keep_their_number() -> None:
    late = GOOD | {"at": "2026-05-02T10:00:00"}
    assert [row.number for row in read(late, GOOD).rows] == [2, 1]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"amount": "12,50"}, "not an amount"),
        ({"amount": "NaN"}, "not an amount"),
        ({"amount": "1e400"}, "whole|not an amount|digits"),
        ({"amount": "12.505"}, "smallest unit"),
        ({"amount": "0"}, "more than zero"),
        ({"amount": "-1"}, "more than zero"),
        ({"amount": None}, "not an amount"),
        ({"currency": "XYZ"}, "currency"),
        ({"currency": None}, "currency"),
        ({"payee": " "}, "payee is missing"),
        ({"at": "yesterday"}, "not a time"),
        ({"at": None}, "not a time"),
        ({"at": "0001-01-01T00:00:00Z"}, "the year must be"),
        ({"at": "9999-12-31T23:59:59Z"}, "the year must be"),
        ({"settled": "maybe"}, "neither yes nor no"),
        ({"bad": "maybe"}, "neither yes nor no"),
        ({"quoted_amount": "free"}, "not an amount"),
    ],
)
def test_a_row_with_a_mistake_is_left_out_and_listed(change: dict[str, Any], message: str) -> None:
    with pytest.raises(CannotRead, match=message):
        read(GOOD | change)
    data = read(GOOD, GOOD | change)
    assert (len(data.rows), data.skipped) == (1, 1)
    assert data.problems[0].startswith("Row 2: ")


def test_a_file_can_have_too_many_rows() -> None:
    with pytest.raises(CannotRead, match="more than 1"):
        read_own_data([GOOD, GOOD], most=1)
    with pytest.raises(CannotRead, match="no payments"):
        read_own_data([])


def test_every_kind_of_file_gives_the_same_payments() -> None:
    rows = [GOOD, GOOD | {"payee": "Käse; und Brot", "amount": "3"}]
    lines = "".join(json.dumps(row) + "\n" for row in rows).encode()
    table = pl.DataFrame(rows)
    parquet = io.BytesIO()
    table.with_columns(pl.col("at").str.to_datetime(time_zone="UTC")).write_parquet(parquet)
    files = {
        "jsonl": [lines],
        "csv": [
            table.write_csv().encode(),
            b"\xef\xbb\xbf" + table.write_csv(separator=";").encode(),
        ],
        "parquet": [parquet.getvalue()],
    }
    expected = read_own_data(rows).rows
    for kind, datas in files.items():
        for data in datas:
            assert read_own_data(rows_of(data, kind)).rows == expected, kind


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        (b"\xff\xfe", "csv"),
        (b"[1]", "jsonl"),
        (b"{", "jsonl"),
        (b"[" * 100_000, "jsonl"),
        (b"no", "parquet"),
        (b"", "xlsx"),
    ],
)
def test_other_files_are_refused(data: bytes, kind: str) -> None:
    with pytest.raises(CannotRead):
        list(rows_of(data, kind))


@pytest.mark.parametrize(
    "text",
    ["no toml", "columns = 5", 'columns = { payee = "amount" }', "more = 1", 'written.time = "x"'],
)
def test_a_wrong_mapping_is_refused(text: str) -> None:
    with pytest.raises(CannotRead, match="mapping"):
        read_layout(text)


def test_two_names_never_become_one() -> None:
    assert name_of("shop-1") == "shop-1"
    assert len({name_of(text) for text in ("a b", "a-b", "a/b", " a b", "ä", "ö", "", "-")}) == 8
