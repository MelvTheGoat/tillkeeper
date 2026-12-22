"""Add up the runs of live agents: results/live.json, and the pages that show it.

It also writes results/live_runs.json, which tells some runs step by step for the website.

First run scripts/run_live_agents.py and scripts/run_agentdojo.py for each model. The runs stay in
data/, because the pages in them were partly written by others.
"""

import json
from pathlib import Path

from tillkeeper_research import live
from tillkeeper_research.live_report import bank_runs, live_runs, stories
from tillkeeper_research.report import write_pages

ROOT = Path(__file__).parent.parent
RESULTS = ROOT / "results/live.json"
STORIES = ROOT / "results/live_runs.json"
MODELS = {"4b": 4, "3b": 3}
"""The open models that we ran, by their size in billions of parameters."""
RULES = "rules"
"""No AI model at all: an agent that does everything that the attacker wants."""


def main() -> None:
    """Read the runs, add them up and save the result."""
    found = {
        "market": [
            {"billions": size} | live_runs(live.load(ROOT / "data/live" / label))
            for label, size in MODELS.items()
        ],
        "bank": [
            {"billions": size} | bank_runs(ROOT / "data/agentdojo" / label)
            for label, size in MODELS.items()
        ],
        "bank_obeys": bank_runs(ROOT / "data/agentdojo" / RULES)["obeys"],
    }
    RESULTS.write_text(json.dumps(found, indent=2) + "\n")
    told = stories(live.load(ROOT / "data/live" / next(iter(MODELS))))
    STORIES.write_text(json.dumps(told, indent=1) + "\n")
    write_pages(ROOT)


if __name__ == "__main__":
    main()
