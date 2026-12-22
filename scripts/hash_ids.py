"""Replace the IDs in a file of payments, so that you can share the file without them.

    python scripts/hash_ids.py payments.csv hidden.csv --ids payee,agent --addresses resource

It needs only Python itself: copy this one file anywhere. The same ID always gets the same new
name, so a report still sees who was paid before. The new names depend on a secret, which stays
with you in a file. Without that secret nobody can find out which name belongs to which ID, not
even by trying every account number there is. Keep the secret if you want to look up a name later.
"""

import argparse
import csv
import hashlib
import hmac
import json
import os
import secrets
import sys
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

LENGTH = 24
"""Letters and numbers of a new name: 96 bits, so two IDs never get the same one by accident."""


def read_secret(path: Path) -> bytes:
    """Read the secret, or make one that only this user can read."""
    if not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            file.write(secrets.token_hex(32))
    secret = bytes.fromhex(path.read_text().strip())
    if len(secret) < 32:
        raise SystemExit(f"{path} does not hold a secret that this program made.")
    return secret


def hide_id(secret: bytes, value: str) -> str:
    """Return the new name of one ID. Big and small letters count as the same in 0x addresses."""
    text = value.strip()
    text = text.lower() if text.lower().startswith("0x") else text
    return "id-" + hmac.new(secret, text.encode(), hashlib.sha256).hexdigest()[:LENGTH]


def hide_address(secret: bytes, value: str) -> str:
    """Hide a web address, but keep that two pages belong to the same site."""
    parts = urlsplit(value.strip())
    if not parts.netloc:
        return hide_id(secret, value)
    site, page = (hide_id(secret, part) for part in (parts.netloc.lower(), parts.path))
    return f"https://{site}.hidden/{page}"


def change(row: dict[str, Any], ways: dict[str, Callable[[str], str]]) -> dict[str, Any]:
    """Hide the chosen columns of one row. Empty ones stay empty."""
    found = dict(row)
    for name, way in ways.items():
        if found.get(name) not in (None, ""):
            found[name] = way(str(found[name]))
    return found


def _json_rows(lines: Iterable[str]) -> Iterator[dict[str, Any]]:
    for line in lines:
        if line.strip():
            yield json.loads(line)


def convert(
    source: Path, target: Path, ways: dict[str, Callable[[str], str]], keep: set[str] | None
) -> int:
    """Write the new file. Columns that are not named are left out. Returns the number of rows."""
    count = 0
    wanted = set(ways) | (keep or set())
    with source.open(encoding="utf-8-sig", newline="") as old:
        is_csv = source.suffix.lower() == ".csv"
        reader = csv.DictReader(old) if is_csv else None
        names = list(reader.fieldnames or []) if reader else []
        if reader and (missing := wanted - set(names)):
            raise SystemExit(f"There is no column {', '.join(sorted(missing))} in {source}.")
        left_out = [name for name in names if name not in wanted]
        with target.open("w", encoding="utf-8", newline="") as new:
            writer = csv.DictWriter(new, [n for n in names if n in wanted]) if reader else None
            if writer:
                writer.writeheader()
            for row in reader or _json_rows(old):
                left_out += [n for n in row if n not in wanted and n not in left_out]
                changed = change({k: v for k, v in row.items() if k in wanted}, ways)
                if writer:
                    writer.writerow(changed)
                else:
                    new.write(json.dumps(changed) + "\n")
                count += 1
    if left_out:
        print(f"Left out: {', '.join(map(str, left_out))}. Name them with --keep if you need them.")
    return count


def _names(text: str) -> list[str]:
    return [name.strip() for name in text.split(",") if name.strip()]


def main(arguments: list[str] | None = None) -> None:
    """Read the options and write the new file."""
    parser = argparse.ArgumentParser(description="Replace the IDs in a file of payments.")
    parser.add_argument("source", type=Path, help="your file: .csv or .jsonl")
    parser.add_argument("target", type=Path, help="the new file")
    parser.add_argument("--ids", default="", help="columns with IDs, with commas between them")
    parser.add_argument("--addresses", default="", help="columns with web addresses")
    parser.add_argument("--keep", default="", help="columns to copy as they are, such as amount")
    parser.add_argument("--secret", type=Path, default=Path("ids.secret"), help="the secret's file")
    args = parser.parse_args(arguments)
    if args.source.suffix.lower() not in (".csv", ".jsonl", ".ndjson"):
        sys.exit("The name of your file must end in .csv or .jsonl.")
    if args.target.exists():
        sys.exit(f"{args.target} exists already.")
    secret = read_secret(args.secret)
    ways: dict[str, Callable[[str], str]] = {
        **{name: lambda value: hide_id(secret, value) for name in _names(args.ids)},
        **{name: lambda value: hide_address(secret, value) for name in _names(args.addresses)},
    }
    count = convert(args.source, args.target, ways, set(_names(args.keep)))
    print(f"Wrote {count:,} rows to {args.target}. Keep {args.secret} to yourself.")


if __name__ == "__main__":
    main()
