"""The dashboards and alerts must use numbers that exist, and every alert needs help in the docs."""

import re
import runpy
from pathlib import Path

import pytest
from prometheus_client import REGISTRY

import tillkeeper.service.state  # noqa: F401 - this makes the numbers

ROOT = Path(__file__).parent.parent
ALERTS = (ROOT / "monitoring/alerts.yaml").read_text()
RUNBOOK = (ROOT / "docs/runbook.md").read_text()
WRITER = runpy.run_path(str(ROOT / "scripts/write_dashboards.py"))
SAMPLE = re.compile(r"\btillkeeper_[a-z_]+")
PIECES = ("", "_total", "_bucket", "_count", "_sum")


def known() -> set[str]:
    """Return the name of every number that the service can send."""
    return {metric.name + piece for metric in REGISTRY.collect() for piece in PIECES}


@pytest.mark.parametrize("name", WRITER["BOARDS"])
def test_the_dashboards_are_up_to_date(name: str) -> None:
    text = (ROOT / f"monitoring/dashboards/{name}.json").read_text()
    assert text == WRITER["board"](name), "run `make generate`"
    assert set(SAMPLE.findall(text)) <= known()


def test_no_dashboard_is_left_over() -> None:
    files = {path.stem for path in (ROOT / "monitoring/dashboards").iterdir()}
    assert files == set(WRITER["BOARDS"])


def test_the_alerts_use_numbers_that_exist() -> None:
    used = set(SAMPLE.findall(ALERTS))
    assert len(used) > 5
    assert used <= known()


def test_every_alert_has_a_part_in_the_runbook() -> None:
    alerts = re.findall(r"- alert: (\w+)\n(?:.*\n)*?\s+labels: \{ severity: (\w+) \}", ALERTS)
    assert len(alerts) == ALERTS.count("- alert:")
    says = {"page": "Look now", "ticket": "This week"}
    parts = re.findall(r"^### (\w+)\n\n\*([\w ]+)\.\*", RUNBOOK, re.MULTILINE)
    assert parts == [(name, says[severity]) for name, severity in alerts]


def test_every_job_is_explained() -> None:
    sources = "".join(p.read_text() for p in (ROOT / "src/tillkeeper/service").glob("*.py"))
    jobs = set(re.findall(r'\bran\("(\w+)"\)', sources))
    table = set(re.findall(r"^\| `(\w+)` \|", RUNBOOK, re.MULTILINE))
    assert len(jobs) > 5
    assert jobs == table | {"sanctions"}, "the sanctions list has an alert of its own"


def test_no_label_clashes_with_the_ones_of_prometheus() -> None:
    labels = {
        label
        for metric in REGISTRY.collect()
        for sample in metric.samples
        for label in sample.labels
        if metric.name.startswith("tillkeeper")
    }
    names = set(re.findall(r"\{\{(\w+)\}\}", str(WRITER["BOARDS"])))
    assert "work" in names
    assert not {"job", "instance"} & (labels | names)


def test_the_dashboards_name_nobody() -> None:
    text = "".join(p.read_text() for p in (ROOT / "monitoring").rglob("*.*"))
    assert "owner=" not in text
    assert "agent=" not in text
