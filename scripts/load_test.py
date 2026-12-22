"""Measure how fast the service started by `make up` answers, and how much power a check takes.

Sends checks from many agents at fixed speeds, one speed after another. A fixed speed shows what
callers feel: if the service falls behind, they wait. The result depends on the machine, so it goes
into the file too.

Every payment goes to one of 50 sellers and is scored by the risk model. The model may not stop
anything here, because an agent that pays this fast looks like one that went wrong.

With --publish, the result goes to results/speed.json and into the docs.
"""

import argparse
import json
import os
import re
import secrets
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from stack import CORE, new_key, new_owner, payment
from tillkeeper_research.report import write_pages

ROOT = Path(__file__).parent.parent
K6 = "grafana/k6@sha256:3d8e5c7f1d53ec59408c2ffbd9943602a0985ffcbd4a2430ec00f3ffca89796e"
PARTS = ("api", "postgres", "redis", "worker")
RATES = (50, 100, 200, 300, 400, 500)
AT_ONCE = 200
"""The most checks that wait for an answer at the same time."""
POLICY = """
version = 1
currency = "USD"
limits = { windows = [{ hours = 1, amount = "1000000" }, { hours = 24, amount = "2000000" }] }
approval = { above = "1000" }
risk = { act = false }
assets = [{ network = "eip155:84532", asset = "0x036CbD53842c5426634e7929541eC2318f3dCF7e" }]
"""


def processor() -> str:
    """Return the name of the processor, as Linux knows it."""
    found = re.search(r"^model name\s*: (.+)$", Path("/proc/cpuinfo").read_text(), re.MULTILINE)
    return found[1] if found else "unknown"


def processor_time() -> dict[str, float]:
    """Return the seconds of processor time that each part has used since it started."""
    with httpx.Client(transport=httpx.HTTPTransport(uds="/var/run/docker.sock")) as docker:
        used = {}
        for part in PARTS:
            name = f"http://docker/containers/tillkeeper-{part}-1/stats"
            reply = docker.get(name, params={"stream": False, "one-shot": True}, timeout=30)
            used[part] = reply.raise_for_status().json()["cpu_stats"]["cpu_usage"]["total_usage"]
    return {part: nanoseconds / 1e9 for part, nanoseconds in used.items()}


def database_size() -> int:
    """Return the size of the database in bytes."""
    ask = "SELECT pg_database_size(current_database())"
    command = ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "postgres", "-Atc", ask]
    done = subprocess.run(command, capture_output=True, text=True, check=True)  # noqa: S603 - every word is ours
    return int(done.stdout)


def send(callers: list[dict[str, Any]], rates: list[int], seconds: int) -> dict[str, Any]:
    """Let k6 send the checks. It runs in a container and uses the network of this machine."""
    plan = {
        "core": CORE,
        "callers": callers,
        "rates": rates,
        "seconds": seconds,
        "at_once": AT_ONCE,
        "run": secrets.token_hex(4),
    }
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "plan.json"
        file.write_text(json.dumps(plan))
        script = ROOT / "scripts/load.js"
        mounts = ["-v", f"{script}:/load.js:ro", "-v", f"{file}:/plan.json:ro"]
        command = ["docker", "run", "--rm", "--network", "host", *mounts, K6, "run", "--quiet"]
        done = subprocess.run([*command, "/load.js"], stdout=subprocess.PIPE, text=True, check=True)  # noqa: S603 - every word is ours
    found: dict[str, Any] = json.loads(done.stdout)
    return found


def measure(owners: int, agents: int, rates: list[int], seconds: int) -> dict[str, Any]:
    """Run the test and return everything that we publish."""
    callers = []
    for _ in range(owners):
        owner, person = new_owner(POLICY)
        for agent in (f"bot-{n}" for n in range(agents)):
            callers.append({"headers": new_key(person, agent), "payment": payment(owner, agent, 1)})
    used, size = processor_time(), database_size()
    found = send(callers, rates, seconds)
    each = {part: (now - used[part]) / found["all"] for part, now in processor_time().items()}
    return {
        "date": datetime.now(UTC).date().isoformat(),
        "machine": {"cores": os.cpu_count(), "processor": processor()},
        "agents": len(callers),
        "owners": owners,
        "seconds": seconds,
        "steps": found["steps"],
        "processor_ms_each": {part: round(seconds * 1000, 2) for part, seconds in each.items()},
        "disk_bytes_each": round((database_size() - size) / found["all"]),
    }


def main() -> None:
    """Run the test and print the result."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owners", type=int, default=10)
    parser.add_argument("--agents", type=int, default=5, help="for each owner")
    parser.add_argument("--rates", type=int, nargs="+", default=RATES, help="checks per second")
    parser.add_argument("--seconds", type=int, default=20, help="for each speed")
    parser.add_argument("--publish", action="store_true", help="write the result into the docs")
    args = parser.parse_args()
    result = measure(args.owners, args.agents, list(args.rates), args.seconds)
    print(json.dumps(result, indent=2))
    if args.publish:
        (ROOT / "results/speed.json").write_text(json.dumps(result, indent=2) + "\n")
        write_pages(ROOT)


if __name__ == "__main__":
    main()
