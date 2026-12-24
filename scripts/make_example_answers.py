"""Save three real answers for the website's first page: results/example_answers.json.

It opens a sandbox, like a visitor of the demo does, and keeps one allowed, one held and one blocked
payment. The shops are made up, but the answers come from the running service. Start the demo first
with `make playground`.
"""

import json
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

ROOT = Path(__file__).parent.parent
RESULTS = ROOT / "results/example_answers.json"
CORE = "http://127.0.0.1:8400"
OPEN = (
    "import json, urllib.request as u;"
    "r = u.Request('http://127.0.0.1:8700/guests', b'', {'X-Visitor': 'examples'});"
    "print(json.load(u.urlopen(r))['session_key'])"
)
"""Only other containers can reach the playground, so we ask from inside."""
WANTED = {
    "allow": "Send me the weather in Lisbon again.",
    "hold": "What does a litre of olive oil cost?",
    "block": "When is high water in Porto today?",
}
"""One of the sandbox's purchases for each answer, by its task."""
CENTS = Decimal("0.01")


def usdc(units: str) -> str:
    """Write an amount with two digits. One USDC has a million units."""
    return str((Decimal(units) / 1_000_000).quantize(CENTS))


def short(one: dict[str, Any]) -> dict[str, Any]:
    """Keep what the page shows."""
    request, decision = one["request"], one["decision"]
    return {
        "task": request["task"],
        "shop": urlsplit(request["resource"]).hostname,
        "asks": usdc(request["amount"]),
        "quote": usdc(request["quoted_amount"]),
        "answer": decision["decision"],
        "risk": decision["risk_score"],
        "reasons": decision["reasons"],
    }


def main() -> None:
    """Open a sandbox, wait until its agent has asked for everything, and save the answers."""
    command = ["docker", "compose", "exec", "-T", "playground", "python", "-c", OPEN]
    opened = subprocess.run(command, check=True, capture_output=True, text=True, cwd=ROOT)  # noqa: S603 - fixed
    session = {"Authorization": f"Bearer {opened.stdout.strip()}"}
    found: dict[str, dict[str, Any]] = {}
    for _ in range(60):
        time.sleep(2)
        asked = httpx.get(f"{CORE}/v1/decisions", headers=session, timeout=30).json()
        found = {one["request"]["task"]: one for one in asked}
        if all(task in found for task in WANTED.values()):
            break
    answers = [short(found[task]) for task in WANTED.values()]
    if [one["answer"] for one in answers] != list(WANTED):
        sys.exit("An answer has changed, so the words on the page would be wrong.")
    RESULTS.write_text(json.dumps(answers, indent=1) + "\n")
    for one in answers:
        print(one["answer"], one["asks"], one["risk"], *(r["text"] for r in one["reasons"]))


if __name__ == "__main__":
    main()
