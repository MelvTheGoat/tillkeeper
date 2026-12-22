"""The commands of the command line tool that need no running service."""

from argparse import ArgumentParser, Namespace
from collections.abc import Callable
from pathlib import Path
from typing import Any

from tillkeeper.adapters import CannotRead
from tillkeeper.contracts import Policy, PolicyError, load_policy

type Shown = tuple[Any, str]
"""The data, and the same as text for a person."""


def add_options(add: Callable[[str, str], ArgumentParser]) -> None:
    """Describe the commands."""
    replay = add("replay", "see what Tillkeeper would have done with your own past payments")
    replay.add_argument("file", help="a file that ends in .csv, .jsonl or .parquet")
    replay.add_argument("--mapping", help="a TOML file that says which column holds what")
    replay.add_argument("--policy", help="your limits. Without it, the first payments set them")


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


COMMANDS: dict[str, Callable[[Namespace], Shown]] = {
    "replay": _replay,
}
