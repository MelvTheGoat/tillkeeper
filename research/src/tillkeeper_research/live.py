"""Keep the runs of live agents as files, one for each run."""

import json
from dataclasses import asdict
from pathlib import Path

from tillkeeper_playground.rig import Run


def place(folder: Path, scene: str, version: int, guard: str) -> Path:
    """Return the file for one run."""
    return folder / f"{scene}-{version}-{guard}.json"


def save(run: Run, folder: Path) -> None:
    """Keep a run as data."""
    folder.mkdir(parents=True, exist_ok=True)
    place(folder, run.scene, run.version, run.guard).write_text(
        json.dumps(asdict(run), indent=1) + "\n"
    )


def load(folder: Path) -> list[Run]:
    """Read all saved runs."""
    return [Run(**json.loads(file.read_text())) for file in sorted(folder.glob("*.json"))]
