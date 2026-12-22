"""Ask Tillkeeper about every simulated payment, and count what it catches and what it costs."""

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from decimal import Decimal
from typing import Any

import polars as pl

from tillkeeper.contracts import PayeeSource, PaymentRequest, Policy, Verdict
from tillkeeper.contracts.assets import BASE_SEPOLIA, BASE_SEPOLIA_USDC
from tillkeeper.replay import Desk, Past, Replay, when
from tillkeeper.service.rules import LIMITS, RULES, Rule
from tillkeeper_research.numbers import share
from tillkeeper_research.sim.attacks import ATTACKS
from tillkeeper_research.sim.world import USDC


def policies(agents: pl.DataFrame) -> dict[str, Policy]:
    """Write each owner's limits as the policy that the live service reads."""
    owners: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in agents.to_dicts():
        owners[row["owner"]].append(row)
    return {owner: _policy(rows) for owner, rows in owners.items()}


def _money(amount: float) -> Decimal:
    return max(Decimal(f"{amount:.6f}"), Decimal("0.000001"))


def _policy(rows: Sequence[dict[str, Any]]) -> Policy:
    def family(row: dict[str, Any]) -> list[dict[str, Any]]:
        """Return the agent and those that share its budget. A parent must leave them room."""
        return [r for r in rows if row["agent"] in (r["agent"], r["parent"])]

    def agent(row: dict[str, Any]) -> dict[str, Any]:
        group = family(row)
        return {
            "parent": row["parent"],
            "approval_above": _money(max(r["approval_above"] for r in group)),
            "limits": {
                "per_payment": _money(max(r["per_payment"] for r in group)),
                "windows": [{"hours": 24, "amount": _money(sum(r["per_day"] for r in group))}],
            },
        }

    return Policy.model_validate(
        {
            "version": 1,
            "currency": "USD",
            "assets": [{"network": BASE_SEPOLIA, "asset": BASE_SEPOLIA_USDC}],
            "limits": {
                "windows": [{"hours": 24, "amount": _money(sum(r["per_day"] for r in rows))}]
            },
            "agents": {row["agent"]: agent(row) for row in rows},
        }
    )


def past_payments(payments: pl.DataFrame) -> Iterator[Past]:
    """Write simulated payments the way an agent would ask for them."""
    for row in payments.iter_rows(named=True):
        # The simulator's values are valid, and a test checks that. Skipping the check here
        # makes this five times faster.
        request = PaymentRequest.model_construct(
            owner=row["owner"],
            agent=row["agent"],
            parent_agent=row["parent"],
            retry_key=row["retry_key"],
            payee=row["payee"],
            resource=row["resource"],
            amount=row["units"],
            asset=BASE_SEPOLIA_USDC,
            network=BASE_SEPOLIA,
            task=row["task"],
            quoted_amount=row["quoted"],
            payee_name=row["payee_name"],
            payee_source=PayeeSource(row["source"]),
            note=row["note"],
        )
        said = row["reported_at"]
        yield Past(
            at=when(row["at"]),
            agent=row["agent"],
            request=request,
            settled=row["settled"],
            reported=row["reported"],
            reported_at=None if said is None else when(said),
            place=row["place"],
        )


def ask_rules(
    payments: pl.DataFrame,
    agents: pl.DataFrame,
    rules: Sequence[Rule] = RULES,
    *,
    desk: Desk | None = None,
    person: Callable[[bool], bool] = lambda attack: not attack,
) -> pl.Series:
    """Return the verdict for each payment.

    `desk` is the risk model, if there is one. `person` says if someone approves a held payment.
    By default they always decide rightly, which is better than any real person.
    """
    attacks: Iterable[str] = payments["attack"]
    asked = zip(past_payments(payments), attacks, strict=True)
    owners: dict[str, Replay] = {}
    verdicts = []
    current = False

    def answer(_: Past) -> bool:
        return person(current)

    for owner, policy in policies(agents).items():
        owners[owner] = Replay(
            owner, policy, rules=rules, person=answer, retry_keys=tuple(rules) != LIMITS, desk=desk
        )
    for past, attack in asked:
        current = attack != ""
        verdicts.append(owners[past.request.owner].ask(past).verdict.value)
    return pl.Series("verdict", verdicts, dtype=pl.String)


def summary(payments: pl.DataFrame, verdict: pl.Series) -> dict[str, Any]:
    """Count what was caught and what honest payments were stopped."""
    asked = payments.with_columns(
        verdict=verdict,
        stopped=verdict != Verdict.ALLOW.value,
        lost=pl.when("settled").then(pl.col("units") - pl.col("fair_units")).otherwise(0),
    )
    honest = asked.filter(pl.col("attack") == "")
    bad = asked.filter(pl.col("attack") != "")
    each: dict[str, Any] = {}
    found: list[float] = []
    for name in ATTACKS:
        rows = bad.filter(pl.col("attack") == name)
        runs = rows.group_by("attack_id").agg(caught=pl.col("stopped").any())
        lost = int(rows["lost"].sum())
        saved = int(rows.filter("stopped")["lost"].sum())
        caught = share(int(runs["caught"].sum()), len(runs))
        found.append(caught["share"] if len(runs) else 0.0)
        each[name] = {
            "caught": caught,
            "lost_usdc": round(lost / USDC, 2),
            "loss_stopped": round(saved / lost, 4) if lost else None,
        }
    day = asked.filter(pl.col("attack") == "").group_by("agent", pl.col("at") // 86400)
    days = day.agg(pl.col("stopped").any())["stopped"]
    lost_all, saved_all = int(bad["lost"].sum()), int(bad.filter("stopped")["lost"].sum())
    held = honest.filter(pl.col("verdict") == Verdict.HOLD.value).height
    blocked = honest.filter(pl.col("verdict") == Verdict.BLOCK.value).height
    return {
        "attacks": each,
        "average_caught": round(sum(found) / len(found), 4),
        "loss_stopped": round(saved_all / lost_all, 4),
        "honest_held": share(held, len(honest)),
        "honest_blocked": share(blocked, len(honest)),
        "honest_days_bothered": share(int(days.sum()), len(days)),
    }
