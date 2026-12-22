"""The page with all results: labels, ranges and weak spots."""

from typing import Any

import pytest
from tillkeeper_research.results_page import write_page

CHART: dict[str, Any] = {
    "id": "parts",
    "title": "What each part adds",
    "says": "An average.",
    "weak": "Expect less in real life.",
    "kind": "simulated",
    "unit": "share",
    "series": ["Caught", "Saved"],
    "rows": [{"name": "Rules", "values": [{"value": 0.5, "low": 0.4, "high": 0.6}, None]}],
    "page": "benchmarks",
}


def test_the_results_page_shows_the_label_the_range_and_the_weak_spot() -> None:
    page = write_page([CHART], "| speed |")
    assert "*Simulated: our own simulator.* An average." in page
    assert "| Rules | 50% (40% to 60%) | - |" in page
    assert "**Where it does badly:** Expect less in real life." in page
    assert "With real AI agents" not in page, "a part without results is left out"
    assert page.endswith("| speed |")


def test_a_new_chart_cannot_be_forgotten() -> None:
    with pytest.raises(ValueError, match="mystery"):
        write_page([CHART | {"id": "mystery"}], "")
