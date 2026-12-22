"""Download the public benchmarks into data/, which git ignores.

Only fixed versions, and only as data: nothing of them is installed or run.
"""

import subprocess
from pathlib import Path

from tillkeeper_research import acb

DATA = Path(__file__).parent.parent / "data"


def fetch(address: str, version: str, folder: Path) -> None:
    """Fetch one version of a repo without checking out its files."""
    folder.mkdir(parents=True, exist_ok=True)
    git = ["git", "-C", str(folder)]
    subprocess.run([*git, "init", "--quiet"], check=True)  # noqa: S603 - fixed words and addresses
    subprocess.run([*git, "fetch", "--quiet", "--depth", "1", address, version], check=True)  # noqa: S603 - fixed words and addresses
    subprocess.run([*git, "cat-file", "-e", version], check=True)  # noqa: S603 - fixed words and addresses
    print(f"{folder.name}: {version}")


if __name__ == "__main__":
    fetch(acb.ADDRESS, acb.VERSION, DATA / "acb")
