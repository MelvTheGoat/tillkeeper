"""Open a sandbox on the running website's services, and answer its agent. Run by CI.

The pages have their own tests with a real browser. This one checks that the parts behind them
work together: website, playground, API, worker, signer and test chain.
"""

import subprocess
import sys
import time
from typing import Any

import httpx
from tillkeeper_demo.chain import balance

SITE, CORE = "http://127.0.0.1:3300", "http://127.0.0.1:8400"
NODE = "http://127.0.0.1:8545"
OPEN = (
    "import json, urllib.request as u;"
    "r = u.Request('http://127.0.0.1:8700/guests', b'', {'X-Visitor': 'try-website'});"
    "print(json.load(u.urlopen(r))['session_key'])"
)
"""Only other containers can reach the playground, so we ask from inside."""


def wait_for(what: str, look: Any) -> Any:
    """Look again and again, for up to three minutes."""
    for _ in range(90):
        if found := look():
            print(f"ok: {what}")
            return found
        time.sleep(2)
    sys.exit(f"This did not happen: {what}")


def main() -> None:
    """Open a sandbox, say yes to one payment, and wait until the money has moved."""
    for path in ("/", "/break", "/api/counters", "/docs/service.md"):
        httpx.get(SITE + path, timeout=30).raise_for_status()
    command = ["docker", "compose", "exec", "-T", "playground", "python", "-c", OPEN]
    opened = subprocess.run(command, check=True, capture_output=True, text=True)  # noqa: S603 - fixed
    session = opened.stdout.strip()
    person = httpx.Client(base_url=CORE, headers={"Authorization": f"Bearer {session}"}, timeout=30)

    held = wait_for(
        "the agent has three questions",
        lambda: len(found := person.get("/v1/holds").json()) == 3 and found,
    )
    chosen = max(held, key=lambda one: int(one["request"]["amount"]))
    seller, price = chosen["request"]["payee"], int(chosen["request"]["amount"])
    answer = f"/v1/holds/{chosen['decision']['decision_id']}/answer"
    with httpx.Client(timeout=30) as chain:
        before = balance(chain, NODE, seller)
        person.post(answer, json={"approve": True}).raise_for_status()
        wait_for(
            "after a yes, the seller has the money on the test chain",
            lambda: balance(chain, NODE, seller) >= before + price,
        )


if __name__ == "__main__":
    main()
