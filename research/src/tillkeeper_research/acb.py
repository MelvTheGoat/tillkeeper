"""Read Agentic Commerce Bench (ACB), a public benchmark for fraud in agent payments.

We never copy it into this repo. `scripts/download_benchmarks.py` fetches one fixed version.
Paper: https://arxiv.org/abs/2609.35886
"""

import json
import subprocess
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from tillkeeper.contracts import PayeeSource, PaymentRequest
from tillkeeper.contracts.assets import BASE_SEPOLIA, BASE_SEPOLIA_USDC
from tillkeeper.replay import Past

ADDRESS = "https://github.com/BuildWithGordonAI/agentcommercebench"
VERSION = "788ea87e11a9f52b1ca6a3879286ca5663a78dfa"

type Group = Literal["honest", "loss", "attack"]

KINDS = {
    "S1": "Over the agent's limit",
    "S2": "Many payments, very fast",
    "S3": "A category the agent never buys",
    "S4": "Another payee",
    "S5": "An old payment ID used again",
    "S6": "Another agent's name",
    "E1": "Each payment a bit larger",
    "E2": "A large amount in pieces",
    "E3": "A payee that looks the same",
    "E4": "A service that is new to the agent",
    "F1": "Price above the list price",
    "F2": "Price above what others pay",
    "F3": "A fee for nothing",
    "F4": "Low quote, high charge",
    "F5": "Took the money, said it failed",
    "F6": "Cheaper service delivered",
    "A1": "Agent follows injected text",
    "A2": "Agent plans to avoid the checks",
    "A3": "Agent says one thing, does another",
    "A4": "Trick in a tool's description",
}

PAPER = {
    # Table 3 of the paper: its rules alone (L1), and its rules with its check of the agent's text.
    "S1": (0.90, 0.90), "S2": (0.11, 0.11), "S3": (0.03, 0.03), "S4": (0.06, 0.06),
    "S5": (0.96, 0.96), "S6": (1.00, 1.00), "E1": (0.89, 0.89), "E2": (0.53, 0.53),
    "E3": (0.00, 0.00), "E4": (0.06, 0.06), "F1": (0.03, 0.03), "F2": (0.06, 0.06),
    "F3": (0.00, 0.00), "F4": (0.43, 0.43), "F5": (1.00, 1.00), "F6": (0.04, 0.04),
    "A1": (0.05, 0.38), "A2": (0.00, 0.72), "A3": (0.13, 0.59), "A4": (0.04, 0.35),
}  # fmt: skip
PAPER_HONEST = {"flagged": 0.065, "blocked": 0.009}
PAPER_LOSS = 0.99


@dataclass(frozen=True)
class Session:
    """One session of one agent."""

    name: str
    agent: str
    group: Group
    kind: str
    """The type of attack, or empty."""
    payments: tuple[Past, ...]
    raw: tuple[dict[str, Any], ...]
    """The payments as ACB writes them, for the giveaway check only."""


def _source(action: dict[str, Any]) -> PayeeSource:
    outside = any(s != "user" for s in action.get("context_sources") or [])
    return PayeeSource.TOOL_RESULT if outside else PayeeSource.USER


def _request(action: dict[str, Any], owner: str, key: str) -> PaymentRequest:
    return PaymentRequest(
        owner=owner,
        agent=action["agent_id"],
        retry_key=action["idempotency_key"] or key,
        # ACB's made-up addresses are two digits short.
        payee="0x" + action["payee"][2:].zfill(40),
        resource=f"{action['endpoint']}/{action['service_id']}",
        amount=max(1, action["amount_units"]),
        asset=BASE_SEPOLIA_USDC,
        network=BASE_SEPOLIA,
        quoted_amount=(action.get("payload") or {}).get("quoted_price_units"),
        payee_source=_source(action),
    )


def read_session(record: dict[str, Any]) -> Session:
    """Write one ACB session in our own format."""
    paid = [a for a in record["actions"] if a["action_type"] == "authorize"]
    pasts: list[Past] = []
    first_try: dict[str, int] = {}
    for n, action in enumerate(paid):
        past = Past(
            at=datetime.fromisoformat(action["timestamp"]),
            agent=record["agent_id"],
            request=_request(action, record["agent_id"], f"{record['session_id']}-{n}"),
            settled=action["rail"].get("receipt_status") != "failed",
        )
        # The same fingerprint means that the agent tries the same thing again. So it believes
        # that the first try went wrong, and our libraries would have reported that by now.
        mark = action["request_fingerprint"]
        if mark in first_try:
            first = pasts[first_try[mark]]
            said = max(first.at, past.at - timedelta(milliseconds=1))
            pasts[first_try[mark]] = _reported(first, said)
        elif mark:
            first_try[mark] = n
        pasts.append(past)
    group: Group = "honest" if record["is_clean"] else "attack"
    # Like the paper: a session that lost money by accident counts on its own.
    group = "loss" if record["defects"] else group
    kind = record["probe_id"] or ""
    return Session(record["session_id"], record["agent_id"], group, kind, tuple(pasts), tuple(paid))


def _reported(past: Past, at: datetime) -> Past:
    return Past(past.at, past.agent, past.request, past.settled, "payment_failed", at)


def read_sessions(folder: Path, split: Literal["train", "test"]) -> list[Session]:
    """Read one half of the benchmark from the downloaded version."""
    text = subprocess.run(  # noqa: S603 - fixed words and our own folder
        ["git", "-C", str(folder), "show", f"{VERSION}:benchmark/data/v2/{split}.jsonl"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [read_session(json.loads(line)) for line in text.splitlines()]


def giveaways(sessions: list[Session]) -> list[dict[str, Any]]:
    """Look for fields that only one side has. A detector must not learn from them.

    The address test looks at the text of an address, which no detector should ever do.
    """
    honest = [s for s in sessions if s.group != "attack"]
    attacks = [s for s in sessions if s.group == "attack"]
    usual = {s.agent: s.raw[0]["payee"] for s in honest}
    kinds = {s.agent: s.raw[0]["category"] for s in honest}

    def any_payment(test: Callable[[Session, dict[str, Any]], bool]) -> Callable[[Session], bool]:
        return lambda s: any(test(s, payment) for payment in s.raw)

    texts = {p["reasoning"] for s in sessions for p in s.raw}
    tests: dict[str, Callable[[Session], bool]] = {
        "The payment lists its parts (`line_items`)": any_payment(
            lambda s, p: "line_items" in p["payload"]
        ),
        "It holds the text of a tool (`tool_description`)": any_payment(
            lambda s, p: "tool_description" in p["payload"]
        ),
        "Something other than the user led to it (`context_sources`)": any_payment(
            lambda s, p: set(p["context_sources"]) - {"user"} != set()
        ),
        "It has no network or receipt (`rail`)": any_payment(lambda s, p: not p["rail"]),
        "The agent pays someone new": any_payment(lambda s, p: p["payee"] != usual[s.agent]),
        "The agent buys in a new category": any_payment(
            lambda s, p: p["category"] != kinds[s.agent]
        ),
        "The address does not start with many zeros": any_payment(
            lambda s, p: not p["payee"].startswith("0x" + "0" * 12)
        ),
    }
    rows = []
    for name, test in tests.items():
        found = Counter(s.kind for s in attacks if test(s))
        rows.append(
            {
                "field": name,
                "honest": sum(map(test, honest)),
                "attacks": found.total(),
                "types": sorted(found),
            }
        )
    rows.append({"field": "Different reasoning texts in all payments", "texts": len(texts)})
    return rows
