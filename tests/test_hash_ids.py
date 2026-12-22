"""The script that hides IDs keeps what a report needs, and nothing else."""

import csv
import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "scripts/hash_ids.py"
ROWS = [
    {
        "payee": "0xAB",
        "agent": "bot",
        "url": "https://Shop.test/a?key=1",
        "amount": "5",
        "mail": "x",
    },
    {"payee": "0xab", "agent": "", "url": "https://shop.test/b", "amount": "6", "mail": "y"},
    {"payee": "0xac", "agent": "bot", "url": "a book", "amount": "7", "mail": "z"},
]
OPTIONS = ("--ids", "payee,agent", "--addresses", "url", "--keep", "amount")


def run(folder: Path, *words: str) -> subprocess.CompletedProcess[str]:
    """Run it the way a person would: with nothing but Python."""
    command = [sys.executable, "-I", str(SCRIPT), *words]
    return subprocess.run(command, cwd=folder, capture_output=True, text=True)  # noqa: S603


def write(folder: Path) -> None:
    with (folder / "mine.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, list(ROWS[0]))
        writer.writeheader()
        writer.writerows(ROWS)
    (folder / "mine.jsonl").write_text("".join(json.dumps(row) + "\n" for row in ROWS))


def test_ids_are_hidden_and_still_the_same(tmp_path: Path) -> None:
    write(tmp_path)
    done = run(tmp_path, "mine.csv", "new.csv", *OPTIONS)
    assert "Left out: mail" in done.stdout, done.stderr
    with (tmp_path / "new.csv").open() as file:
        one, two, three = csv.DictReader(file)
    assert one["payee"] == two["payee"] != three["payee"]
    assert (one["agent"], two["agent"]) == (three["agent"], "")
    assert one["url"].rpartition("/")[0] == two["url"].rpartition("/")[0]
    assert one["url"] != two["url"]
    assert [row["amount"] for row in (one, two, three)] == ["5", "6", "7"]
    text = (tmp_path / "new.csv").read_text().lower()
    assert not any(word in text for word in ("0xa", "bot", "shop", "key", "book", "mail"))

    run(tmp_path, "mine.jsonl", "new.jsonl", *OPTIONS)
    rows = [json.loads(line) for line in (tmp_path / "new.jsonl").read_text().splitlines()]
    assert rows == [one, two, three]


def test_another_secret_gives_other_names(tmp_path: Path) -> None:
    write(tmp_path)
    for name in ("a", "b"):
        run(tmp_path, "mine.csv", f"{name}.csv", *OPTIONS, "--secret", f"{name}.secret")
    assert (tmp_path / "a.csv").read_text() != (tmp_path / "b.csv").read_text()
    assert (tmp_path / "a.secret").stat().st_mode & 0o077 == 0, "only the user can read it"


def test_mistakes_write_nothing(tmp_path: Path) -> None:
    write(tmp_path)
    (tmp_path / "bad.secret").write_text("ab")
    for words in (
        ("mine.csv", "mine.jsonl", *OPTIONS),
        ("mine.csv", "new.csv", "--ids", "typo"),
        ("mine.xlsx", "new.csv", *OPTIONS),
        ("mine.csv", "new.csv", *OPTIONS, "--secret", "bad.secret"),
    ):
        assert run(tmp_path, *words).returncode != 0
        assert not (tmp_path / "new.csv").exists()
    assert "mail" in (tmp_path / "mine.jsonl").read_text()
