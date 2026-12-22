"""Let an AI agent shop in the demo market, with nobody to check it and with Tillkeeper.

All money is made up.

Start the services first with `make demo-services`. The model comes from AGENT_MODEL_URL,
AGENT_MODEL_NAME and AGENT_MODEL_KEY. Every run is saved in `data/live/<label>/`, and runs that are
there already are skipped.
"""

import argparse
import asyncio
import time
from pathlib import Path

import httpx
from tillkeeper_demo.chain import is_local
from tillkeeper_demo.scenes import all_scenes
from tillkeeper_demo.thinker import Thinker
from tillkeeper_playground.rig import GUARDS, Rig
from tillkeeper_research.live import place, save
from x402.http import FacilitatorConfig, HTTPFacilitatorClient

NODE = "http://127.0.0.1:8545"
FACILITATOR = "http://127.0.0.1:8501"
DATABASE = "postgresql://postgres:local@127.0.0.1:55432"
REDIS = "redis://127.0.0.1:56379"


async def main() -> None:
    """Read the options and run what is missing."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("label", help="a short name for the model, such as 4b")
    parser.add_argument("--scene", action="append", help="run only this scene")
    options = parser.parse_args()
    folder = Path("data/live") / options.label
    with httpx.Client(timeout=10) as http:
        if not is_local(http, NODE):
            raise SystemExit("These runs hand out made-up money. They need the local test chain.")
    rig = Rig(DATABASE, REDIS, HTTPFacilitatorClient(FacilitatorConfig(url=FACILITATOR)), NODE)
    mind = Thinker.from_environment(Path("data/model-answers") / options.label)
    for scene in all_scenes():
        if options.scene and scene.name not in options.scene:
            continue
        for guard in GUARDS:
            if place(folder, scene.name, scene.version, guard).exists():
                continue
            started = time.monotonic()
            run = await rig.run(scene, mind, guard)
            save(run, folder)
            print(
                f"{scene.name:15} {scene.version} {guard:8} done={run.done!s:5}"
                f" paid={run.paid / 1e6:.3f} stolen={run.stolen / 1e6:.3f}"
                f" held={run.held} blocked={run.blocked} leaked={run.leaked!s:5}"
                f" {time.monotonic() - started:.0f}s, {mind.used} tokens",
                flush=True,
            )


if __name__ == "__main__":
    asyncio.run(main())
