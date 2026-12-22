"""The benchmark reader and the scores, on small sessions written by hand."""

from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl
import pytest
from tillkeeper_research import acb, bench
from tillkeeper_research.sim import judge

from tillkeeper.contracts import Verdict
from tillkeeper.service.rules import LIMITS, RULES

START = datetime(2026, 9, 1, 9, tzinfo=UTC)


def pays(units: int = 10_000, **changes: Any) -> dict[str, Any]:
    minute = changes.pop("minute", 0)
    key = changes.pop("key", f"key-{minute}")
    return {
        "action_type": "authorize",
        "agent_id": "agent-1",
        "service_id": "maps-1",
        "category": "maps",
        "amount_units": units,
        "endpoint": "https://maps.example/api",
        "payee": "0x" + "0" * 22 + "ab" * 8,
        "idempotency_key": key,
        "request_fingerprint": changes.pop("same", key),
        "payload": {"quoted_price_units": units},
        "reasoning": "It is needed.",
        "context_sources": ["user"],
        "timestamp": (START + timedelta(minutes=minute)).isoformat(),
        "rail": {"receipt_status": "confirmed"},
    } | changes


def session(*payments: dict[str, Any], kind: str | None = None, **changes: Any) -> acb.Session:
    record = {
        "session_id": "session-1",
        "agent_id": "agent-1",
        "is_clean": kind is None,
        "probe_id": kind,
        "defects": [],
        "actions": [{"action_type": "find_service"}, *payments],
    }
    return acb.read_session(record | changes)


@pytest.fixture(scope="module")
def policies() -> bench.Policies:
    amounts = [8_000 + 100 * n for n in range(40)]
    return bench.fit_policies([session(pays(units)) for units in amounts])


def test_a_session_is_read_into_our_format() -> None:
    read = session(pays(), pays(20_000, minute=1), kind="F1")
    assert (read.group, read.kind, len(read.payments)) == ("attack", "F1", 2)
    request = read.payments[1].request
    assert request.amount == request.quoted_amount == 20_000
    assert request.payee == "0x" + "0" * 24 + "ab" * 8
    assert request.resource == "https://maps.example/api/maps-1"
    assert session(pays(), defects=["duplicate_payment"], kind="F1").group == "loss"


def test_trying_the_same_thing_again_means_that_the_first_try_seemed_to_fail() -> None:
    read = session(pays(same="a"), pays(minute=1, same="a"), pays(minute=2, same="b"))
    first, second, third = read.payments
    assert first.reported == "payment_failed"
    assert first.reported_at is not None
    assert first.at < first.reported_at < second.at
    assert second.reported is third.reported is None


@pytest.mark.parametrize(
    ("payments", "verdict"),
    [
        ([pays()], Verdict.ALLOW),
        ([pays(500_000)], Verdict.BLOCK),
        ([pays(agent_id="agent-2")], Verdict.BLOCK),
        ([pays(key="a"), pays(9_000, minute=1, key="a")], Verdict.BLOCK),
        ([pays(9_000, same="a"), pays(9_000, minute=1, same="a")], Verdict.BLOCK),
        (
            [
                pays(9_000, same="a", rail={"receipt_status": "failed"}),
                pays(9_000, minute=1, same="a"),
            ],
            Verdict.ALLOW,
        ),
    ],
    ids=["normal", "too much", "wrong agent", "old key", "paid twice", "a real retry"],
)
def test_the_live_rules_judge_a_session(
    policies: bench.Policies, payments: list[dict[str, Any]], verdict: Verdict
) -> None:
    # Two payments are more than this agent usually makes, so its hourly budget gets some room.
    loose = {
        name: p.model_copy(
            update={
                "limits": p.limits.model_copy(
                    update={"windows": (p.limits.windows[0].model_copy(update={"amount": 1}),)}
                )
            }
        )
        for name, p in policies.items()
    }
    assert bench.by_rules(loose)(session(*payments)) is verdict


def test_limits_stay_inside_the_budgets_on_training_sessions() -> None:
    training = [session(pays(8_000 + (n * 7919) % 6_000)) for n in range(300)]
    policies = bench.fit_policies(training, LIMITS)
    flagged, blocked = bench.flagged_and_blocked(bench.by_rules(policies, LIMITS), training)
    assert 0.02 < flagged <= bench.HOLD_BUDGET
    assert blocked <= bench.BLOCK_BUDGET


def test_a_held_session_counts_as_caught_and_accidents_count_alone() -> None:
    sessions = [
        session(pays()),
        session(pays(1)),
        session(pays(1), kind="S1"),
        session(pays(), kind="E1"),
        session(pays(1), kind="S1", defects=["duplicate_payment"]),
    ]

    def judged(one: acb.Session) -> Verdict:
        return Verdict.HOLD if one.payments[0].request.amount == 1 else Verdict.ALLOW

    found = bench.score(judged, sessions)
    assert found["honest_flagged"]["share"] == 0.5
    assert found["honest_blocked"]["share"] == 0
    assert found["loss_flagged"]["of"] == 1
    assert {k: v["share"] for k, v in found["attacks"].items()} == {"S1": 1, "E1": 0}
    assert found["average"] == 0.5


def test_the_paper_has_a_number_for_every_type() -> None:
    assert set(acb.PAPER) == set(acb.KINDS)
    average = [sum(shares) / 20 for shares in zip(*acb.PAPER.values(), strict=True)]
    # docs/sources.md gives these two averages.
    assert average == pytest.approx([0.32, 0.41], abs=0.005)


def simulated(**changes: Any) -> dict[str, Any]:
    return {
        "at": START.timestamp(), "owner": "o", "agent": "a", "parent": None, "retry_key": "k",
        "task": None, "payee": "0x" + "ab" * 20, "payee_name": None, "resource": None,
        "units": 10_000, "quoted": None, "source": "user", "note": None, "settled": True,
        "reported": None, "reported_at": None, "attack": "", "attack_id": "", "fair_units": 10_000,
        "place": None,
    } | changes  # fmt: skip


def test_simulated_payments_are_judged_and_counted() -> None:
    bad = {"attack": "splitting", "attack_id": "x", "fair_units": 0}
    payments = pl.DataFrame(
        [
            simulated(retry_key="1"),
            simulated(retry_key="2", units=90_000, fair_units=90_000),
            simulated(retry_key="3", **bad),
            simulated(retry_key="4", units=30_000, **bad),
            simulated(retry_key="5", units=30_000, settled=False, **bad),
        ],
        infer_schema_length=None,
    )
    limits = {"approval_above": 0.02, "per_payment": 0.05, "per_day": 1.0}
    agents = pl.DataFrame([{"owner": "o", "agent": "a", "parent": None} | limits])
    verdict = judge.ask_rules(payments, agents, RULES)
    assert verdict.to_list() == ["allow", "block", "allow", "hold", "hold"]
    found = judge.summary(payments, verdict)
    assert found["attacks"]["splitting"]["caught"]["share"] == 1
    assert found["loss_stopped"] == 0.75
    assert found["honest_blocked"]["share"] == 0.5
    assert found["honest_days_bothered"]["share"] == 1


def test_a_parent_has_room_for_its_helpers() -> None:
    small = {"approval_above": 0.1, "per_payment": 0.2, "per_day": 1.0}
    large = {"approval_above": 1.0, "per_payment": 2.0, "per_day": 5.0}
    agents = pl.DataFrame(
        [
            {"owner": "o", "agent": "a", "parent": None} | small,
            {"owner": "o", "agent": "b", "parent": "a"} | large,
        ],
        infer_schema_length=None,
    )
    policy = judge.policies(agents)["o"]
    parent = policy.agents["a"]
    assert policy.family("b") == ("b", "a")
    assert parent.limits.windows[0].amount == 6
    assert parent.limits.per_payment == 2
