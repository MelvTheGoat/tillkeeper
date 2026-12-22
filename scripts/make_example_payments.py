"""Write examples/payments.csv: made-up card payments of three agents, to try `tillkeeper replay`.

They come from our simulator. It makes payments of a few cents, like the ones on x402 today, so we
multiply each amount to get a file that looks like card payments of a small company.
"""

import csv
from decimal import Decimal
from pathlib import Path
from typing import Any

from tillkeeper_research.tools import simulated

ROOT = Path(__file__).parent.parent
SEED, AGENTS, DAYS = 23, 3, 35
"""We picked a seed with attacks in it. With others, such as 57, Tillkeeper costs more than it
saves."""
TIMES = 500
CENT = Decimal("0.01")


def rows(seed: int = SEED) -> list[dict[str, Any]]:
    """Return the rows, with column names that a company might use."""
    made = [row for row in simulated(seed, AGENTS, DAYS) if row["settled"]]
    names: dict[str, str] = {}
    return [
        {
            "date": row["at"],
            "merchant": names.setdefault(row["payee"], f"merchant-{len(names) + 1:03}"),
            "amount": max(CENT, (Decimal(row["amount"]) * TIMES).quantize(CENT)),
            "currency": "USD",
            "agent": row["agent"].rpartition(".")[2],
            "disputed": "yes" if row["bad"] else "no",
        }
        for row in made
    ]


def main() -> None:
    """Write the file."""
    found = rows()
    with (ROOT / "examples/payments.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, list(found[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(found)


if __name__ == "__main__":
    main()
