"""The commands of the command line tool that need no running service.

`replay` works everywhere. `simulate`, `attack` and `bench` need the test tools, which are only in
the repo, because they are large and nobody needs them to check payments.
"""

import json
from argparse import ArgumentParser, Namespace
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

from tillkeeper.adapters import CannotRead
from tillkeeper.contracts import Policy, PolicyError, load_policy

MOST_LINES = 60

type Shown = tuple[Any, str]
"""The data, and the same as text for a person."""


def add_options(add: Callable[[str, str], ArgumentParser]) -> None:
    """Describe the commands."""
    replay = add("replay", "see what Tillkeeper would have done with your own past payments")
    replay.add_argument("file", help="a file that ends in .csv, .jsonl or .parquet")
    replay.add_argument("--mapping", help="a TOML file that says which column holds what")
    replay.add_argument("--policy", help="your limits. Without it, the first payments set them")
    simulate = add("simulate", "make up payments, some of them attacks, for tests")
    simulate.add_argument("--out", required=True, help="the file to write, such as payments.jsonl")
    simulate.add_argument("--agents", type=int, default=30)
    simulate.add_argument("--days", type=int, default=30)
    simulate.add_argument("--seed", type=int, default=1, help="the same seed gives the same file")
    simulate.add_argument("--dry-run", action="store_true", help="count them, but write no file")
    attack = add("attack", "let a simulated attack loose on your limits")
    attack.add_argument("kind", help='the attack, such as "slow_drain". Use "list" to see all')
    attack.add_argument("--policy", help="your limits. Without it, the simulator makes some up")
    attack.add_argument("--seed", type=int, default=1, help="the same seed gives the same attack")
    add("bench", "run a public benchmark. Download it first, with scripts/download_benchmarks.py")


def _policy(args: Namespace) -> Policy | None:
    try:
        return load_policy(Path(args.policy)) if args.policy else None
    except (PolicyError, UnicodeDecodeError) as error:
        raise CannotRead(f"policy: {error}") from error


def _replay(args: Namespace) -> Shown:
    # Only this command needs the rules and the model. The others should start fast.
    from tillkeeper.own_data import read_layout, read_own_data, rows_of
    from tillkeeper.own_report import report_on, show_report
    from tillkeeper.risk.model import load_model

    path = Path(args.file)
    layout = read_layout(Path(args.mapping).read_text("utf-8")) if args.mapping else None
    data = read_own_data(rows_of(path.read_bytes(), path.suffix[1:].lower()), layout)
    report = report_on(data, load_model(), _policy(args))
    return report.model_dump(mode="json"), show_report(report)


def _tools() -> ModuleType:
    try:
        from tillkeeper_research import tools
    except ImportError as error:
        raise CannotRead(
            "this command needs the test tools. Get the repo, then run it with `uv run`"
        ) from error
    return tools


def _simulate(args: Namespace) -> Shown:
    if args.agents < 1 or args.days < 1:
        raise CannotRead("agents and days must be at least 1")
    rows = list(_tools().simulated(args.seed, args.agents, args.days))
    bad = sum(row["bad"] for row in rows)
    if not args.dry_run:
        text = "".join(json.dumps(row) + "\n" for row in rows)
        Path(args.out).write_text(text, encoding="utf-8")
    found = {"payments": len(rows), "bad": bad, "file": None if args.dry_run else args.out}
    end = "Nothing was written." if args.dry_run else f"They are in {args.out}."
    return found, f"Simulated {len(rows):,} payments, {bad:,} of them in attacks. {end}"


def _attack(args: Namespace) -> Shown:
    tools = _tools()
    if args.kind == "list":
        return list(tools.KINDS), "\n".join(tools.KINDS)
    if args.kind not in tools.KINDS:
        raise CannotRead(f"kind: must be one of {', '.join(tools.KINDS)}")
    found = tools.run_attack(args.kind, args.seed, _policy(args))
    lines = [f"{found['label']}: {args.kind}, seed {found['seed']}. Attack payments have a *"]
    rows = found["payments"]
    if len(rows) > MOST_LINES:
        lines.append(f"The last {MOST_LINES} of {len(rows):,} payments. Add --json to see all")
    for row in rows[-MOST_LINES:]:
        mark = "*" if row["attack"] else " "
        line = f"{row['at'][:16]} {mark} {row['amount']:>10} USDC  {row['payee'][:10]}"
        lines.append(f"{line}  {row['decision']:<5}  {row['reason']}".rstrip())
    wanted, got = found["attacker_wanted"], found["attacker_got"]
    lines.append(f"The attack was after {wanted:g} USDC, and got {got:g} USDC.")
    return found, "\n".join(lines)


def _bench(_: Namespace) -> Shown:
    try:
        found = _tools().benchmark()
    except FileNotFoundError as error:
        raise CannotRead(str(error)) from error
    lines = [found["label"]]
    for name in ("limits", "rules"):
        loss, honest = found[name]["loss_flagged"], found[name]["honest_flagged"]
        lines.append(
            f"  {name}: stops {loss['share']:.1%} of the attacks that lose money,"
            f" and {honest['share']:.1%} of the honest payments"
        )
    return found, "\n".join([*lines, "The risk model has its own results: docs/models.md"])


COMMANDS: dict[str, Callable[[Namespace], Shown]] = {
    "replay": _replay,
    "simulate": _simulate,
    "attack": _attack,
    "bench": _bench,
}
