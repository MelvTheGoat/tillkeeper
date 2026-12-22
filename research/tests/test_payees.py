"""Facts about payees: fake buyers must not count."""

import polars as pl
import pytest
from tillkeeper_research.payees import careful_buyers, find_anchors, payee_facts

from tillkeeper.service.payees import PayeeFactsRow

DAY = 86400
type Row = tuple[str, str, float, int]


def payments(*rows: Row) -> pl.DataFrame:
    """Each row is payer, payee, USDC and the day."""
    return pl.DataFrame(
        [
            {"payer": a, "payee": b, "units": round(c * 1e6), "time": 1_700_000_000 + d * DAY}
            for a, b, c, d in rows
        ]
    )


def honest_market() -> list[Row]:
    """30 buyers that each buy at 4 of 12 shops, twice."""
    return [
        (f"buyer-{n}", f"shop-{(n + k * 5) % 12}", 0.5, day)
        for n in range(60)
        for k in range(4)
        for day in (0, 9)
    ]


def count_of(found: pl.DataFrame, payee: str) -> float:
    return float(found.filter(pl.col("payee") == payee)["careful_buyers"].item())


def test_a_shop_with_only_fake_buyers_is_worth_nothing() -> None:
    fakes = [(f"fake-{n}", "trap", 1.0, day) for n in range(500) for day in (1, 2)]
    everything = payments(*honest_market(), *fakes)
    anchors = find_anchors(everything, count=12)
    assert "trap" not in anchors, "500 buyers that never bought anywhere else"
    assert len(anchors) == 12
    found = careful_buyers(everything, anchors)
    assert count_of(found, "trap") == 0
    assert count_of(found, "shop-0") > 10


def test_a_buyer_counts_by_the_money_it_spent_elsewhere() -> None:
    found = careful_buyers(
        payments(
            ("full", "new", 0.1, 0),
            ("full", "new", 0.1, 1),
            ("full", "anchor", 7.0, 1),
            ("once", "new", 0.1, 0),
            ("once", "anchor", 7.0, 1),
            ("part", "new", 0.1, 0),
            ("part", "new", 0.1, 1),
            ("part", "anchor", 0.25, 1),
            ("only", "new", 50.0, 0),
        ),
        {"anchor"},
    )
    assert count_of(found, "new") == pytest.approx(1 + 0.5 + 0.25)
    assert count_of(found, "anchor") == 0, "money spent at a seller itself does not count for it"


def test_the_facts_fit_the_live_service() -> None:
    facts = payee_facts(
        payments(("a", "x", 1.0, 0), ("a", "x", 1.0, 4), ("b", "x", 2.0, 2), ("a", "y", 3.0, 5)),
        {"y"},
    )
    rows = [PayeeFactsRow.model_validate_json(line) for line in _lines(facts)]
    first = rows[0]
    assert (first.payee, first.buyers, first.came_back_share) == ("x", 2, 0.5)
    assert first.same_price_share == pytest.approx(2 / 3)
    assert first.buyers_per_day == pytest.approx(0.5)
    assert first.careful_buyers == 1
    assert (first.until - first.first_seen).days == 5


def _lines(facts: pl.DataFrame) -> list[str]:
    dates = pl.col("first_seen", "until").dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return facts.with_columns(dates).write_ndjson().splitlines()
