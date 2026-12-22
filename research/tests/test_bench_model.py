"""How the risk model is tested on the outside benchmark."""

import math

import numpy as np
import pytest
from tillkeeper_research import bench_model
from tillkeeper_research.acb import Session

from tillkeeper.contracts import Verdict


def _session(name: str, agent: str) -> Session:
    return Session(name, agent, "honest", "", (), ())


def test_no_agent_is_in_two_parts_of_the_benchmark() -> None:
    sessions = [_session(f"{a}-{n}", f"agent-{a}") for a in range(23) for n in range(3)]
    parts = bench_model.folds(sessions)
    assert sum(map(len, parts)) == len(set().union(*parts)) == 23


@pytest.mark.parametrize(("stopped", "left"), [(0, 10), (4, 6), (10, 0)])
def test_the_model_gets_what_the_rules_leave_of_the_budget(stopped: int, left: int) -> None:
    sessions = [_session(str(n), "a") for n in range(100)]
    rules = [Verdict.HOLD] * stopped + [Verdict.ALLOW] * (100 - stopped)
    scores = np.random.default_rng(1).permutation(100).astype(float)
    judged = bench_model.Judged(sessions, rules, scores)
    said = list(judged.answers(judged).values())
    assert sum(v is not Verdict.ALLOW for v in said) == 10 == stopped + left
    assert sum(v is Verdict.BLOCK for v in said) == 1


def test_no_budget_left_means_that_the_model_stays_silent() -> None:
    already = np.array([True] * 11 + [False] * 89)
    assert bench_model.limit_for(np.arange(100.0), already, 0.1) == math.inf
