"""Try to pay without a real approval, on the service started by `make up`.

Every line must say "ok". The script ends with an error if one does not.
"""

import sys
import threading
from pathlib import Path
from typing import Any

import httpx
from stack import CORE, SIGNER, Headers, new_key, new_owner, payment, to_sign

POLICY = Path(__file__).parent.parent / "examples/policy.toml"
failures: list[str] = []


def expect(what: str, found: object, wanted: object) -> None:
    """Print one result."""
    good = found == wanted
    print(f"{'ok  ' if good else 'FAIL'} {what}" + ("" if good else f": {found!r}, not {wanted!r}"))
    if not good:
        failures.append(what)


def check(agent: Headers, request: dict[str, Any]) -> dict[str, Any]:
    """Ask Tillkeeper about a payment."""
    reply = httpx.post(f"{CORE}/v1/checks", json=request, headers=agent)
    answer: dict[str, Any] = reply.raise_for_status().json()
    return answer


def sign(token: object, details: dict[str, Any]) -> str:
    """Ask the signer for a signature. Returns "signed" or the error code."""
    reply = httpx.post(f"{SIGNER}/sign", json={"token": token, "payment": details})
    return "signed" if reply.status_code == 200 else str(reply.json()["error"]["code"])


def main() -> None:
    """Run every try."""
    owner, person = new_owner(POLICY.read_text(encoding="utf-8"))
    agent = new_key(person, "research-bot")
    request = payment(owner, "research-bot", 10_000)
    answer = check(agent, request)
    token = answer["approval_token"]
    expect("a small payment is allowed", answer["decision"], "allow")

    expect("no token: the signer refuses", sign(None, to_sign(request)), "invalid_request")
    expect("made-up token: refused", sign("tk1.e30.AAAA", to_sign(request)), "token_invalid")
    head, body, signature = token.split(".")
    changed = f"{head}.{body[:-2]}AA.{signature}"
    expect("changed token: refused", sign(changed, to_sign(request)), "token_invalid")
    for what, change in {
        "another payee": {"payee": "0x" + "cd" * 20},
        "a higher amount": {"amount": "10001"},
    }.items():
        other = to_sign(request, **change)
        expect(f"{what}: refused", sign(token, other), "token_mismatch")
    fake = {"allowance": "al1.e30.AAAA", "payment": to_sign(request, retry_key="x")}
    reply = httpx.post(f"{SIGNER}/sign", json=fake)
    expect("made-up allowance: refused", reply.json()["error"]["code"], "token_invalid")
    allowance = httpx.get(f"{CORE}/v1/allowance", headers=agent).raise_for_status().json()
    expect("no allowance unless the owner wants one", allowance["allowance"], None)

    results: list[str] = []
    tries = [
        threading.Thread(target=lambda: results.append(sign(token, to_sign(request))))
        for _ in range(100)
    ]
    for each in tries:
        each.start()
    for each in tries:
        each.join()
    expect("one token used 100 times at once signs once", results.count("signed"), 1)
    expect("the other 99 are refused", results.count("token_used"), 99)

    big = check(agent, payment(owner, "research-bot", 5_000_000))
    expect("too much: blocked", big["decision"], "block")
    expect("a blocked payment has no token", big["approval_token"], None)
    stop = httpx.post(f"{CORE}/v1/stops/remove", json={"kind": "all"}, headers=agent)
    expect("an agent cannot turn off a stop switch", stop.status_code, 403)
    policy = httpx.put(f"{CORE}/v1/policy", json={"text": "x"}, headers=agent)
    expect("an agent cannot change the policy", policy.status_code, 403)
    for path in ("tokens/tok_1", "allowance-payments/0"):
        peek = httpx.post(f"{SIGNER}/{path}", headers=agent)
        expect(f"an agent cannot ask the signer for {path}", peek.status_code, 401)

    httpx.post(f"{CORE}/v1/stops", json={"kind": "all"}, headers=person).raise_for_status()
    stopped = check(agent, payment(owner, "research-bot", 10_000))
    expect("a person can stop everything", stopped["decision"], "block")
    if failures:
        sys.exit(f"{len(failures)} failed")


if __name__ == "__main__":
    main()
