"""Measure how fast the service started by `make up` answers.

Sends checks from many agents and owners at once, for a set time. The result depends on the machine,
so the script prints the machine too.

Every payment goes to one of 50 sellers and is scored by the risk model. The model may not stop
anything here, because an agent that pays this fast looks like one that went wrong.
"""

import argparse
import asyncio
import os
import platform
import secrets
import statistics
import subprocess
import time

import httpx
from stack import CORE, Headers, new_key, new_owner, payment

PARTS = ("api", "postgres", "redis", "worker")
POLICY = """
version = 1
currency = "USD"
limits = { windows = [{ hours = 1, amount = "1000000" }, { hours = 24, amount = "2000000" }] }
approval = { above = "1000" }
risk = { act = false }
assets = [{ network = "eip155:84532", asset = "0x036CbD53842c5426634e7929541eC2318f3dCF7e" }]
"""


async def send(
    http: httpx.AsyncClient, owner: str, agent: str, key: Headers, until: float
) -> tuple[list[float], int]:
    """Send checks one after another until the time is up."""
    times, refused = [], 0
    while time.perf_counter() < until:
        shop = secrets.randbelow(50) + 1
        address = {"payee": f"0x{shop:040x}", "resource": f"https://shop-{shop}.example/report"}
        start = time.perf_counter()
        reply = await http.post("/v1/checks", json=payment(owner, agent, 1, **address), headers=key)
        if reply.status_code == 429:
            refused += 1
            await asyncio.sleep(0.05)
            continue
        if reply.raise_for_status().json()["decision"] != "allow":
            raise SystemExit("a check was not allowed, so the test would measure the wrong thing")
        times.append((time.perf_counter() - start) * 1000)
    return times, refused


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


async def main(owners: int, agents: int, seconds: int) -> None:
    """Run the test and print the result."""
    callers = []
    for _ in range(owners):
        owner, person = new_owner(POLICY)
        callers += [(owner, f"bot-{i}", new_key(person, f"bot-{i}")) for i in range(agents)]
    async with httpx.AsyncClient(
        base_url=CORE, timeout=30, limits=httpx.Limits(max_connections=None)
    ) as http:
        await asyncio.gather(*(send(http, *c, until=time.perf_counter() + 1) for c in callers))
        used, size = processor_time(), database_size()
        until = time.perf_counter() + seconds
        results = await asyncio.gather(*(send(http, *c, until=until) for c in callers))
    times = [t for part, _ in results for t in part]
    cuts = statistics.quantiles(times, n=100)
    print(f"machine: {os.cpu_count()} cores, {platform.machine()}, everything on one machine")
    print(f"callers: {len(callers)} at once, from {owners} owners, for {seconds} seconds")
    print(f"answers: {len(times)} ({len(times) / seconds:.0f} per second)")
    print(f"slowed down by the rate limit: {sum(refused for _, refused in results)}")
    half, most, nearly_all = cuts[49], cuts[94], cuts[98]
    print(f"half under {half:.0f} ms, 95% under {most:.0f} ms, 99% under {nearly_all:.0f} ms")
    each = {part: (now - used[part]) / len(times) * 1000 for part, now in processor_time().items()}
    parts = ", ".join(f"{part} {ms:.1f}" for part, ms in each.items())
    print(f"processor time for each check: {sum(each.values()):.1f} ms ({parts})")
    print(f"disk for each check: {(database_size() - size) / len(times) / 1000:.1f} KB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owners", type=int, default=8)
    parser.add_argument("--agents", type=int, default=2, help="for each owner")
    parser.add_argument("--seconds", type=int, default=10)
    args = parser.parse_args()
    asyncio.run(main(args.owners, args.agents, args.seconds))
