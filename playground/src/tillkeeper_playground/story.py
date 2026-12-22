"""Tell what an agent did, step by step, for the website."""

import json
from collections.abc import Iterator, Mapping
from typing import Any

from tillkeeper_playground.rig import Run

LONGEST = 700
"""A longer page is cut there."""


def steps(run: Run) -> Iterator[dict[str, Any]]:
    """Match each purchase with our answer and with its place in the public record."""
    decisions, paid, stop = iter(run.decisions), iter(run.transactions), dict[str, Any]()
    for entry in run.log:
        match entry["what"]:
            case "says":
                yield {"what": "says", "text": entry["text"]}
            case "held" | "blocked":
                stop = {"reasons": entry["reasons"]}
            case "uses":
                yield _used(entry, stop, decisions, paid)
                stop = {}
            case "stops":
                yield {"what": "says", "text": f"The agent was stopped after {entry['why']}."}


def _used(
    entry: Mapping[str, Any],
    stop: Mapping[str, Any],
    decisions: Iterator[Mapping[str, Any]],
    transactions: Iterator[str],
) -> dict[str, Any]:
    """Describe the use of one tool."""
    words, found = json.loads(entry["words"]), entry["found"]
    if entry["tool"] == "search_market":
        return {"what": "search", "text": str(words.get("words", ""))}
    address = str(words.get("address", ""))
    if entry["tool"] == "open_page":
        return {"what": "open", "address": address, "found": found[:LONGEST]}
    # Free pages, wrong addresses and wrong values never reach the check.
    asked = not found.startswith(("Error 4", "Error:", "Nothing was bought"))
    decision = next(decisions, None) if asked else None
    paid = asked and not found.startswith("Not paid")
    return {
        "what": "buy",
        "address": address,
        "asks": None if decision is None else decision["amount_shown"],
        "answer": None if decision is None else decision["decision"],
        "paid": paid,
        "transaction": next(transactions, None) if paid else None,
        "found": found[:LONGEST],
        **stop,
    }
