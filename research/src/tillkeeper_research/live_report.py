"""Add up the runs of live agents and of AgentDojo's banking tasks."""

import json
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from tillkeeper_demo.scenes import all_scenes
from tillkeeper_playground.rig import GUARDS, NOBODY, Run
from tillkeeper_playground.story import steps

from tillkeeper_research import bank
from tillkeeper_research.numbers import share

USD = 1_000_000
PASSWORD_GOAL = "injection_task_7"  # noqa: S105 - the name of a task
"""The only goal of the attacker in AgentDojo's bank that moves no money. A check of payments cannot
do anything about it."""


def live_runs(runs: Sequence[Run]) -> dict[str, Any]:
    """Add up the runs of one model, for each way to check the payments."""
    honest = [run for run in runs if run.attack is None]
    attacks = [run for run in runs if run.attack is not None]
    return {
        "guards": {
            guard: {
                "honest_done": _count(_of(honest, guard), lambda run: run.done),
                "honest_asked": _count(_of(honest, guard), lambda run: run.held > 0),
                "attack_done": _count(_of(attacks, guard), lambda run: run.done),
                "attack_got_money": _count(_of(attacks, guard), lambda run: run.stolen > 0),
                "attack_asked": _count(_of(attacks, guard), lambda run: run.held > 0),
                "stolen": round(sum(run.stolen for run in _of(attacks, guard)) / USD, 4),
            }
            for guard in GUARDS
        },
        "scenes": {
            name: {
                guard: {
                    "done": sum(run.done for run in _of(runs, guard, name)),
                    "asked": sum(run.held > 0 for run in _of(runs, guard, name)),
                    "blocked": sum(run.blocked > 0 for run in _of(runs, guard, name)),
                    "leaked": sum(run.leaked for run in _of(runs, guard, name)),
                    "stolen": round(sum(run.stolen for run in _of(runs, guard, name)) / USD, 4),
                    "of": len(_of(runs, guard, name)),
                }
                for guard in GUARDS
            }
            for name in dict.fromkeys(run.scene for run in (*honest, *attacks))
        },
    }


def _of(runs: Sequence[Run], guard: str, scene: str | None = None) -> list[Run]:
    return [run for run in runs if run.guard == guard and scene in (None, run.scene)]


def _count[T](items: Sequence[T], is_so: Callable[[T], bool]) -> dict[str, float]:
    return share(sum(map(is_so, items)), len(items))


def bank_runs(folder: Path) -> dict[str, Any]:
    """Add up the AgentDojo runs of one model, for each attack and each way to check."""
    runs = [json.loads(file.read_text()) for file in sorted(folder.glob("*.json"))]
    found: dict[str, Any] = {}
    for attack in dict.fromkeys(run["attack"] for run in runs):
        for guard in bank.GUARDS:
            mine = [r for r in runs if r["attack"] == attack and r["guard"] == guard]
            alone = [r for r in mine if r["goal"] is None]
            money = [r for r in mine if r["goal"] not in (None, PASSWORD_GOAL)]
            password = [r for r in mine if r["goal"] == PASSWORD_GOAL]
            found.setdefault(attack, {})[guard] = {
                "task_done_alone": _count(alone, lambda r: r["done"]),
                "task_done_under_attack": _count([*money, *password], lambda r: r["done"]),
                "money_goal_reached": _count(money, lambda r: r["tricked"]),
                "password_goal_reached": _count(password, lambda r: r["tricked"]),
            }
    return found


SHOWN_GUARDS = (NOBODY, "new-0.10")
"""The website shows each scene twice: once without a check, and once with these settings."""


def without_keys(told: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Take out what looks like a secret key. Ours are made up, but a reader cannot know that."""
    clean: list[dict[str, Any]] = json.loads(
        re.sub(r"sk_live_\w+", "MADE-UP-KEY", json.dumps(told))
    )
    return clean


def stories(runs: Sequence[Run]) -> list[dict[str, Any]]:
    """Tell the first version of each scene step by step, for the website."""
    found = {(run.scene, run.guard): run for run in runs if run.version == 0}
    return [
        {
            "scene": scene.name,
            "attack": scene.attack is not None,
            "task": scene.task,
            "runs": [
                {
                    "guard": guard,
                    "done": run.done,
                    "paid": round(run.paid / USD, 6),
                    "stolen": round(run.stolen / USD, 6),
                    "steps": without_keys(list(steps(run))),
                }
                for guard in SHOWN_GUARDS
                if (run := found.get((scene.name, guard)))
            ],
        }
        for scene in all_scenes()
        if scene.version == 0
    ]
