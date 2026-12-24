"""The report on past payments counts every payment once, and says what it assumes."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from tests.test_own_data import GOOD
from tillkeeper.adapters import CannotRead
from tillkeeper.contracts import Policy
from tillkeeper.own_data import read_layout, read_own_data, rows_of
from tillkeeper.own_report import OwnReport, report_on
from tillkeeper.risk.model import load_model


def shop_days(days: int = 60, **changes: Any) -> list[dict[str, Any]]:
    """An agent that buys two small things a day."""
    start = datetime(2026, 1, 1, 9, tzinfo=UTC)
    return [
        {
            "at": (start + timedelta(days=day, hours=hour)).isoformat(),
            "payee": f"shop-{hour}",
            "amount": f"{2 + (day * 7 + hour) % 5}.00",
            "currency": "USD",
            "agent": "buyer",
        }
        | changes
        for day in range(days)
        for hour in (0, 3)
    ]


def report(rows: list[dict[str, Any]], policy: str = "") -> OwnReport:
    given = Policy.model_validate(POLICY | {"limits": LIMITS}) if policy else None
    return report_on(read_own_data(rows), load_model(), given)


LIMITS = {"per_payment": "20.00", "windows": [{"hours": 24, "amount": "50.00"}]}
POLICY = {
    "version": 1,
    "currency": "USD",
    "approval": {"above": "6.50"},
    "assets": [{"network": "card", "asset": "USD"}],
}


def test_without_a_policy_the_first_payments_set_the_limits() -> None:
    thief = {"payee": "thief", "amount": "500.00", "bad": True}
    rows = shop_days(bad=False)
    rows[100] |= thief
    found = report(rows)
    assert (found.learned_from, found.payments) == (30, 90)
    assert (found.per_payment, found.per_day) == (Decimal(12), Decimal(30))
    assert found.answers["block"].payments == 1  # type: ignore[index]
    assert (found.examples[0].row, found.examples[0].bad) == (101, True)
    assert found.money is not None
    assert (found.money.bad.payments, found.money.kept) == (1, Decimal(500))
    assert found.range is None
    assert (
        found.money.result == found.money.kept - found.money.questions_cost - found.money.stops_cost
    )


def test_the_same_answers_as_the_counts() -> None:
    found = report([*shop_days(), *shop_days(1, payee="new", amount="7.00")], "own")
    assert found.learned_from == 0
    assert found.limits == "your_policy"
    assert sum(count.payments for count in found.answers.values()) == found.payments == 122
    assert sum(count.amount for count in found.answers.values()) == found.total
    stopped = found.payments - found.answers["allow"].payments  # type: ignore[index]
    assert sum(r.payments for r in found.reasons) == stopped > 0
    assert sum(e.payments for e in found.examples) == stopped


def test_without_labels_there_is_only_a_range() -> None:
    found = report([*shop_days(), *shop_days(1, amount="19.00")], "own")
    assert found.money is None
    assert found.range is not None
    assert found.range.if_all_were_bad >= Decimal(38)
    assert found.range.if_all_were_fine > 0


def test_a_person_costs_time_and_misses_things() -> None:
    """Two held payments, one of them bad. The numbers follow from costs.toml."""
    rows = shop_days(bad=False)
    rows += shop_days(1, payee="fine", amount="7.00", bad=False)[:1]
    rows += shop_days(1, payee="thief", amount="10.00", bad=True)[1:]
    found = report(rows, "own")
    assert found.answers["hold"].payments == found.work.questions == 2  # type: ignore[index]
    assert found.work.minutes == 4
    assert found.money is not None
    assert found.money.kept == Decimal("9.20")  # 20% unanswered, and 90% of the rest are seen.
    assert found.money.questions_cost == Decimal("3.16")  # 4 minutes of 0.79.
    assert found.money.stops_cost == Decimal("1.58")  # 20% of 7.90.


def test_too_little_or_mixed_data_needs_a_policy() -> None:
    with pytest.raises(CannotRead, match="at least 40"):
        report(shop_days(10))
    with pytest.raises(CannotRead, match="several currencies"):
        report([*shop_days(), GOOD | {"currency": "EUR"}])


def test_a_retry_is_not_a_second_payment() -> None:
    rows = shop_days(retry_key="same")
    found = report([rows[0], rows[0]], "own")
    assert (found.payments, found.repeated) == (1, 1)


ROOT = Path(__file__).parent.parent


def test_the_example_files_fit_together() -> None:
    layout = read_layout((ROOT / "examples/mapping.toml").read_text())
    data = read_own_data(rows_of((ROOT / "examples/payments.csv").read_bytes(), "csv"), layout)
    found = report_on(data, load_model())
    assert (found.skipped, found.payments + found.learned_from) == (0, 974)
    assert found.money is not None
    assert 0 < found.money.kept < found.money.bad.amount, "it catches much, but not everything"


def test_the_saved_report_of_the_website_looks_like_a_real_one() -> None:
    saved = json.loads((ROOT / "web/test/report.json").read_text())
    assert OwnReport.model_validate_json(json.dumps(saved)).model_dump(mode="json") == saved


def test_the_report_on_the_public_website_is_what_people_get() -> None:
    """Write it with `tillkeeper replay examples/payments.csv --mapping examples/mapping.toml`."""
    layout = read_layout((ROOT / "examples/mapping.toml").read_text())
    data = read_own_data(rows_of((ROOT / "examples/payments.csv").read_bytes(), "csv"), layout)
    saved = json.loads((ROOT / "results/example_report.json").read_text())
    assert report_on(data, load_model()).model_dump(mode="json") == saved


def test_a_no_by_a_person_is_not_worth_more_than_the_person() -> None:
    """A payment that is blocked because of a "no" counts like one that a person looked at."""
    rows = shop_days(bad=False)
    rows += [
        row | {"payee": "thief", "amount": "10.00", "bad": True}
        for row in shop_days(1)
        for _ in range(2)
    ]
    found = report(rows, "own")
    assert found.money is not None
    assert found.money.bad.payments == 4
    assert found.money.kept <= Decimal("0.92") * 4 * 10
