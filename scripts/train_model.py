"""Train the payment risk model and save it in src/tillkeeper/risk/payment-risk.json.

It takes about ten minutes. The same code and seeds give the same model. A new model replaces the
old one only after the gates in research/tests/test_model.py have passed.
"""

import argparse
import json
from functools import partial, reduce
from operator import add
from pathlib import Path

from tillkeeper_research import training
from tillkeeper_research.helpers import helpers
from tillkeeper_research.sim.settings import read_settings

from tillkeeper.risk.model import CURRENT

ROOT = Path(__file__).parent.parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="a name for the new model, such as 1")
    version = parser.parse_args().version
    settings = read_settings(ROOT / "results/payments.json")
    with helpers() as pool:
        some = partial(training.read_world, settings=settings, to_train=True)
        train_on = reduce(add, pool.map(some, training.TRAIN_ON))
        set_on = reduce(
            add, pool.map(partial(training.read_world, settings=settings), training.SET_ON)
        )
    print(f"train on {len(train_on.about):,} payments, set limits on {len(set_on.about):,}")
    model = training.fit(training.samples(train_on))
    data = training.save(model, version, set_on)
    CURRENT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(f"{CURRENT.stat().st_size / 1e6:.1f} MB, {len(data['scale'])} points on the scale")


if __name__ == "__main__":
    main()
