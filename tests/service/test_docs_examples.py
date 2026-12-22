"""Run the examples in the pages for agents and for other payments, exactly as written."""

import asyncio
import json
import re
from pathlib import Path

import pytest

from tillkeeper import cli
from tillkeeper.mcp_server import TOOLS

pytestmark = pytest.mark.anyio
ROOT = Path(__file__).parents[2]
PAGE = (ROOT / "docs/for-agents.md").read_text()
OTHER = (ROOT / "docs/other-payments.md").read_text()
EXAMPLE = re.compile(r"<!-- test: (\d+) -->\n```bash\n(.*?)```", re.DOTALL)
EXAMPLES = EXAMPLE.findall(PAGE)


@pytest.mark.parametrize(("code", "script"), [*EXAMPLES, *EXAMPLE.findall(OTHER)])
async def test_the_example_works(
    env: dict[str, str], tmp_path: Path, code: str, script: str
) -> None:
    (tmp_path / "examples").symlink_to(ROOT / "examples")
    process = await asyncio.create_subprocess_exec(
        "bash",
        "-c",
        script,
        env=env,
        cwd=tmp_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await asyncio.wait_for(process.communicate(), 20)
    assert process.returncode == int(code), out.decode()
    if "case $?" in script:
        assert out.decode() == "pay\n"


def test_every_command_that_asks_something_is_tested() -> None:
    assert len(EXAMPLES) == 5
    blocks = re.findall(r"```bash\n(.*?)```", PAGE, re.DOTALL)
    assert [b for b in blocks if b not in dict(map(reversed, EXAMPLES))] == ["uv tool install .\n"]


def test_every_command_about_other_payments_is_tested() -> None:
    assert OTHER.count("```bash") == len(EXAMPLE.findall(OTHER)) == 2


def test_the_page_lists_every_exit_code_and_tool() -> None:
    rows = dict(re.findall(r"^\| (\d+) \| (.+) \|$", PAGE, re.MULTILINE))
    assert rows == {str(code): meaning for code, meaning in cli.EXIT_CODES.items()}
    for tool in TOOLS:
        assert f"| `{tool}` |" in PAGE


def test_the_json_can_be_copied() -> None:
    for block in re.findall(r"```json\n(.*?)```", PAGE, re.DOTALL):
        assert json.loads(block)
