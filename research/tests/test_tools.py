"""The commands `simulate`, `attack` and `bench`, and the report on somebody's own data."""

import json
from pathlib import Path
from typing import Any

import pytest
from tillkeeper_research import tools, training
from tillkeeper_research.sim import judge
from tillkeeper_research.sim.attacks import ATTACKS
from tillkeeper_research.watch import ModelDesk

from tillkeeper import cli
from tillkeeper.replay import OwnerDesk, Replay
from tillkeeper.risk.model import load_model


def run(capsys: pytest.CaptureFixture[str], *words: str) -> tuple[int, Any]:
    code = cli.run(words)
    return code, json.loads(capsys.readouterr().out)


def test_a_made_up_file_can_be_replayed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "payments.jsonl"
    size = ("--agents", "4", "--days", "30", "--seed", "3")
    code, planned = run(capsys, "simulate", "--out", str(path), *size, "--dry-run")
    assert (code, planned["file"], path.exists()) == (0, None, False)
    code, made = run(capsys, "simulate", "--out", str(path), *size)
    assert (code, made["payments"]) == (0, planned["payments"])
    code, report = run(capsys, "replay", str(path))
    assert (code, report["skipped"]) == (0, 0)
    read = report["payments"] + report["learned_from"] + report["repeated"]
    assert read == made["payments"]
    assert report["money"]["bad"]["payments"] <= made["bad"]


def test_every_attack_can_be_tried(capsys: pytest.CaptureFixture[str]) -> None:
    code, kinds = run(capsys, "attack", "list")
    assert (code, kinds) == (0, list(ATTACKS))
    for kind in ("creeping_price", "leaked_secret"):
        code, found = run(capsys, "attack", kind)
        assert (code, found["label"]) == (0, "Simulated")
        assert found["attacker_got"] <= found["attacker_wanted"]
        assert any(row["attack"] for row in found["payments"])
    code, error = run(capsys, "attack", "unknown")
    assert (code, error["error"]["code"]) == (30, "invalid_request")


def test_own_limits_stop_more(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    policy = tmp_path / "policy.toml"
    text = (tools.ROOT / "examples/policy.toml").read_text()
    policy.write_text(text.replace("only_allowed = false", "only_allowed = true"))
    code, found = run(capsys, "attack", "slow_drain", "--policy", str(policy))
    assert (code, found["attacker_got"]) == (0, 0)


def test_mistakes_are_explained(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "a.csv").write_text("x\n1\n")
    (tmp_path / "a.toml").write_text("x = 1\n")
    for words in (
        ("replay", str(tmp_path / "nothing.csv")),
        ("replay", str(tmp_path / "a.csv")),
        ("replay", str(tmp_path / "a.csv"), "--mapping", str(tmp_path / "a.toml")),
        ("replay", str(tmp_path / "a.csv"), "--policy", str(tmp_path / "a.toml")),
        ("simulate", "--out", str(tmp_path / "b"), "--agents", "0"),
    ):
        code, error = run(capsys, *words)
        assert (code, error["error"]["code"]) == (30, "invalid_request"), words
        assert error["error"]["fields"]


def test_the_benchmark_says_what_is_missing(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(tools, "ROOT", tmp_path)
    code, error = run(capsys, "bench")
    assert code == 30
    assert "download_benchmarks" in error["error"]["fields"][0]


def test_one_owner_alone_gets_the_same_answers_as_in_our_measurements() -> None:
    """The report uses its own small memory. It must not differ from the one we test with."""
    world = tools._world(3, 6, 20)
    policies = judge.policies(world.agents)
    model = load_model()
    shared = ModelDesk(model, training.watcher_for(world))
    old = {name: Replay(name, policy, desk=shared) for name, policy in policies.items()}
    new = {
        name: Replay(name, policy, desk=OwnerDesk(model, policy))
        for name, policy in policies.items()
    }
    for past in judge.past_payments(world.payments):
        # Our worlds also hold what agents report later. A file of past payments does not.
        assert past.reported is None or past.reported_at is not None
        if past.reported is not None:
            continue
        owner = past.request.owner
        assert old[owner].ask(past) == new[owner].ask(past)
