"""The numbers for the dashboards: right, and without a name of anybody."""

from collections.abc import Callable

import pytest
from prometheus_client import REGISTRY, generate_latest

from tests.service.conftest import AGENT, HELPER, SHOP, Api
from tillkeeper.contracts import PaymentRequest
from tillkeeper.service.checks import Checks

pytestmark = pytest.mark.anyio
type Pay = Callable[..., PaymentRequest]


def value(name: str, **labels: str) -> float:
    found = REGISTRY.get_sample_value(f"tillkeeper_{name}", labels)
    return 0.0 if found is None else found


async def test_requests_and_answers_are_counted(api: Api, pay: Pay) -> None:
    def seen() -> list[float]:
        return [
            value("request_seconds_count", path="/v1/checks", status="200"),
            value("request_seconds_count", path="/v1/decisions/{decision_id}", status="404"),
            value("request_seconds_count", path="other", status="404"),
            value("checks_total", answer="allow", scored_by="model"),
            value("checks_total", answer="hold", scored_by="model"),
            value("reasons_total", reason="needs_approval"),
        ]

    before = seen()
    cheap = pay(0.01).model_dump(mode="json", exclude_none=True)
    for body in (cheap, cheap, pay(0.6).model_dump(mode="json", exclude_none=True)):
        await api.http.post("/v1/checks", json=body, headers=api.agent)
    await api.http.get(f"/v1/decisions/dec_{'0' * 24}", headers=api.agent)
    await api.http.get("/wp-admin.php")
    after = [new - old for new, old in zip(seen(), before, strict=True)]
    assert after == [3, 1, 1, 1, 1, 1], "a retry is a request, but not a new check"


async def test_no_number_names_anybody(model_checks: Checks, pay: Pay) -> None:
    await model_checks.check(AGENT, pay(0.01, task="Buy a secret report"))
    await model_checks.check(HELPER, pay(0.6))
    text = generate_latest().decode()
    for private in ("acme", AGENT.agent, HELPER.agent, SHOP, "seller.example", "report", "ada"):
        assert private not in text.lower().replace("reported", "")
