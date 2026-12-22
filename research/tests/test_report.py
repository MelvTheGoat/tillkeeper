"""The tables in the docs come from the result files, and show no wallet."""

import re
from pathlib import Path

import pytest
from tillkeeper_research import report
from tillkeeper_research.charts import write_charts

ROOT = Path(__file__).parents[2]


@pytest.mark.parametrize("page", report.PAGES)
def test_the_page_shows_the_newest_results(page: str) -> None:
    text = (ROOT / page).read_text()
    assert report.fill(text, report.write_tables(ROOT / "results")) == text, "run make results"


def test_the_website_shows_the_newest_results() -> None:
    written = (ROOT / "results/charts.json").read_text()
    assert written == write_charts(ROOT / "results"), "run scripts/report_benchmarks.py again"


def test_the_page_with_all_results_is_up_to_date() -> None:
    assert (ROOT / "docs/results.md").read_text() == report.results_page(ROOT / "results")


def test_no_result_names_a_wallet_or_a_transaction() -> None:
    for file in (ROOT / "results").iterdir():
        assert not re.search(r"0x[0-9a-fA-F]{8}", file.read_text()), file


@pytest.mark.parametrize(
    ("value", "text"),
    [(0, "0"), (0.0001, "0.0001"), (0.00001, "0.00001"), (0.0185, "0.0185"), (12.34, "12.3"),
     (99.96, "100"), (1234.5, "1,234"), (1_000_000, "1,000,000")],
)  # fmt: skip
def test_numbers_are_easy_to_read(value: float, text: str) -> None:
    assert report.number(value) == text


@pytest.mark.parametrize(
    ("value", "text"),
    [(0, "$0.00"), (0.004, "$0.004"), (0.0057, "$0.0057"), (0.04, "$0.04"), (0.4, "$0.40"),
     (-12.206, "-$12.21"), (1234.5, "$1,234")],
)  # fmt: skip
def test_amounts_are_easy_to_read(value: float, text: str) -> None:
    assert report.dollars(value) == text


def test_an_unknown_place_is_a_mistake() -> None:
    with pytest.raises(KeyError):
        report.fill("<!-- table: nothing -->\n<!-- end -->", {})
