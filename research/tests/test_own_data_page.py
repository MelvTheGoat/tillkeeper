"""Run the commands on the page about own data, exactly as they are written."""

import re
import subprocess
import sys
from os import environ
from pathlib import Path

import pytest

from tillkeeper.own_data import Columns, read_layout

ROOT = Path(__file__).parents[2]
PAGE = (ROOT / "docs/bring-your-own-data.md").read_text()
EXAMPLES = re.findall(r"<!-- test: (\d+) -->\n```bash\n(.*?)```", PAGE, re.DOTALL)


def test_every_command_is_tested() -> None:
    assert len(EXAMPLES) == PAGE.count("```bash") == 4


@pytest.mark.parametrize(("code", "script"), EXAMPLES)
def test_the_command_works(tmp_path: Path, code: str, script: str) -> None:
    for folder in ("examples", "scripts"):
        (tmp_path / folder).symlink_to(ROOT / folder)
    path = f"{Path(sys.executable).parent}:{environ['PATH']}"
    done = subprocess.run(  # noqa: S603 - our own page
        ["/bin/bash", "-ec", script],
        cwd=tmp_path,
        env={**environ, "PATH": path, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == int(code), done.stderr
    assert done.stdout


def test_the_page_lists_every_column() -> None:
    rows = re.findall(r"^\| (`.+?`) \|", PAGE, re.MULTILINE)
    assert set(re.findall(r"`(\w+)`", " ".join(rows))) == set(Columns.model_fields)


def test_the_mapping_on_the_page_can_be_copied() -> None:
    [example] = re.findall(r"```toml\n(.*?)```", PAGE, re.DOTALL)
    assert read_layout(example).columns.payee == "merchant"
