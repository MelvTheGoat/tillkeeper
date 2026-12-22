"""Runs of live agents are kept as files."""

import json
from pathlib import Path

from tillkeeper_playground.rig import Run
from tillkeeper_research import live


def test_runs_can_be_saved_and_read(tmp_path: Path) -> None:
    said = [{"what": "says"}]
    run = Run("s", 1, None, "basic", True, 5, 0, False, 1, 0, 0, 0.5, said, [], ["0x1"])
    live.save(run, tmp_path)
    assert live.load(tmp_path) == [run]


def test_older_files_without_transactions_still_work(tmp_path: Path) -> None:
    run = Run("s", 1, None, "basic", True, 5, 0, False, 1, 0, 0, 0.5, [], [])
    live.save(run, tmp_path)
    [file] = tmp_path.iterdir()
    data = json.loads(file.read_text())
    del data["transactions"]
    file.write_text(json.dumps(data))
    assert live.load(tmp_path)[0].transactions == ()
