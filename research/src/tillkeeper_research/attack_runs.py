"""Pick simulated attacks for the website, with the answer that each payment got.

They come from worlds that no model has seen, and are picked by chance. So the website also shows
the ones that got through.
"""

import random
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from statistics import median
from typing import Any

from tillkeeper.contracts import ERRORS, Verdict
from tillkeeper.contracts.codes import SENTENCES
from tillkeeper.replay import Answer
from tillkeeper_research import money
from tillkeeper_research.numbers import share
from tillkeeper_research.sim.attacks import ATTACKS
from tillkeeper_research.sim.run import Simulation
from tillkeeper_research.sim.world import USDC

SIZES = {10: "cents", 100: "dimes", 1000: "dollars"}
"""How much money is at stake: usual payments of about 4 cents, 40 cents or 4 dollars."""
EACH = 3
"""Runs to show for each attack and size."""
FIRST, BEFORE, AFTER = 12, 8, 20
"""Of a long attack we show its first payments, and those before and after the first stop."""


@dataclass
class Attack:
    """One attack on one agent, with the agent's honest payments in between."""

    kind: str
    agent: str
    starts: float
    rows: list[dict[str, Any]] = field(default_factory=list)
    """Every payment from the first bad one to the last bad one."""


@dataclass
class Notes:
    """Hears about every payment of a replay, and keeps what belongs to an attack."""

    size: int
    attacks: dict[str, Attack] = field(default_factory=dict)
    usual: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    """What each agent paid for honest things."""
    _open: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    _paid: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))

    def note(self, row: Mapping[str, Any], answer: Answer) -> None:
        """Take down one payment."""
        agent, name = row["agent"], row["attack_id"]
        usd = row["units"] * self.size / USDC
        if name and name not in self.attacks:
            self.attacks[name] = Attack(row["attack"], agent, row["at"])
            self._open[agent].append(name)
        entry = {
            "seconds": row["at"],
            "usd": usd,
            "payee": row["payee"],
            "new": row["payee"] not in self._paid[agent],
            "bad": bool(name),
            "answer": answer.verdict.value,
            "why": _why(answer, self.size),
            "asked": answer.asked,
            "paid": answer.paid,
            "stolen": money.loss_of(row) * self.size if answer.paid else 0.0,
            "tried": money.loss_of(row) * self.size,
        }
        for one in self._open[agent]:
            if not name or name == one:
                self.attacks[one].rows.append(entry)
        if not name:
            self.usual[agent].append(usd)
        if answer.paid:
            self._paid[agent].add(row["payee"])


def _why(answer: Answer, size: int) -> str:
    """Return the main reason for a stop. An amount in it grows with the payments."""
    if answer.verdict is Verdict.ALLOW:
        return ""
    if answer.error:
        return ERRORS[answer.error].message
    reason = answer.reasons[0]
    before, amount, _ = SENTENCES[reason.code].partition("{limit}")
    if not amount:
        return reason.text
    shown = reason.text.removeprefix(before).split(" ")[0].rstrip(".")
    return reason.text.replace(shown, f"${_usd(float(shown) * size):,.2f}", 1)


def replay(seed: int, world: Simulation, size: int) -> Notes:
    """Ask the live rules and the live model about a whole world, with payments of this size."""
    notes = Notes(size)
    money.replay(seed, world, money.WAYS[f"cheapest_{size}"], notes.note)
    return notes


def shown(attack: Attack, usual: Sequence[float]) -> dict[str, Any]:
    """Describe one attack for the website. Payees get letters, never an address."""
    last = max(n for n, row in enumerate(attack.rows) if row["bad"])
    rows, names = attack.rows[: last + 1], dict[str, str]()
    for row in rows:
        names.setdefault(row["payee"], _letters(len(names)))
    bad = [row for row in rows if row["bad"]]
    stopped = [row for row in bad if row["answer"] != Verdict.ALLOW]
    first = stopped[0] if stopped else None
    return {
        "usual_usd": _usd(median(usual)) if usual else None,
        "tried_usd": _usd(sum(row["tried"] for row in bad)),
        "stolen_usd": _usd(sum(row["stolen"] for row in bad)),
        "payments": len(bad),
        "caught_after": bad.index(first) + 1 if first else None,
        "caught_after_seconds": round(first["seconds"] - attack.starts) if first else None,
        "honest_stopped": sum(r["answer"] != Verdict.ALLOW for r in rows if not r["bad"]),
        "rows": [
            part
            if isinstance(part, int)
            else [
                round(part["seconds"] - attack.starts),
                _usd(part["usd"]),
                names[part["payee"]],
                int(part["new"]),
                int(part["bad"]),
                part["answer"],
                part["why"],
                int(part["paid"]),
            ]
            for part in _short(rows, rows.index(first) if first else 0)
        ],
    }


def _short(rows: Sequence[dict[str, Any]], stop: int) -> Iterator[dict[str, Any] | int]:
    """Leave out payments of a long attack. A number says how many are missing at that place."""
    missing = 0
    for n, row in enumerate(rows):
        if n < FIRST or stop - BEFORE <= n <= stop + AFTER:
            if missing:
                yield missing
            missing = 0
            yield row
        else:
            missing += 1
    if missing:
        yield missing


def _letters(number: int) -> str:
    """Return A, B, ... Z, then A2, B2 and so on."""
    turn, letter = divmod(number, 26)
    return chr(ord("A") + letter) + (str(turn + 1) if turn else "")


def _usd(value: float) -> float:
    return float(f"{value:.3g}") if value < 100 else round(value, 2)


def pick(notes: Sequence[Notes], *, seed: int = 0) -> dict[str, dict[str, Any]]:
    """Pick some attacks of each kind by chance, and count how many were caught in all."""
    found: dict[str, dict[str, Any]] = {}
    for kind in ATTACKS:
        mine = [(note, a) for note in notes for a in note.attacks.values() if a.kind == kind]
        rng = random.Random(f"{seed}/{kind}")  # noqa: S311 - picks examples, not secrets
        ran = [(note, a) for note, a in mine if a.rows]
        caught = sum(any(r["bad"] and r["answer"] != "allow" for r in a.rows) for _, a in ran)
        tried = sum(row["tried"] for _, a in ran for row in a.rows if row["bad"])
        stolen = sum(row["stolen"] for _, a in ran for row in a.rows if row["bad"])
        # Some attacks fail by themselves, and no money moves. They count, but show little.
        worth = [(n, a) for n, a in ran if any(row["tried"] for row in a.rows if row["bad"])] or ran
        found[kind] = {
            "caught": share(caught, len(ran)),
            "tried_usd": _usd(tried),
            "stolen_usd": _usd(stolen),
            "runs": [
                shown(a, note.usual[a.agent])
                for note, a in rng.sample(worth, k=min(EACH, len(worth)))
            ],
        }
    return found
