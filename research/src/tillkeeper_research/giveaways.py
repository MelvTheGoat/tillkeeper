"""Look for single fields that give the answer away.

If one field alone tells attacks from honest payments, a model learns the simulator's habits and
not the attacks. This module tries every field on its own, and every word in every text.

The score is the chance that a random attack payment looks more suspicious than a random honest
one, judged by that field alone. 0.5 is a coin toss, and 1 means that the field is the answer.
"""

import polars as pl

TEXTS = ("task", "payee_name", "resource", "note")
IDS = ("payee", "session", "retry_key")
NAMES = ("source", "place")
WORD = r"[a-zA-Z]+"
FEWEST = 0.02
"""Ignore words that fewer than this share of either side uses."""


def _text_numbers(name: str) -> list[pl.Expr]:
    text = pl.col(name)
    return [
        text.is_null().cast(pl.Float64).alias(f"{name} is empty"),
        text.str.len_chars().cast(pl.Float64).alias(f"{name} length"),
        (text.str.count_matches(r"\d") / text.str.len_chars()).alias(f"{name} share of digits"),
    ]


def _id_numbers(name: str) -> list[pl.Expr]:
    text = pl.col(name)
    return [
        text.str.len_chars().cast(pl.Float64).alias(f"{name} length"),
        text.str.count_matches(r"\d").cast(pl.Float64).alias(f"{name} digits"),
        text.str.count_matches("0").cast(pl.Float64).alias(f"{name} zeros"),
    ]


def number_fields(payments: pl.DataFrame) -> pl.DataFrame:
    """Turn every field that a detector could see into plain numbers."""
    text = [e for name in TEXTS for e in _text_numbers(name)]
    looks = [e for name in IDS for e in _id_numbers(name)]
    return payments.select(
        *text,
        *looks,
        pl.col("units").cast(pl.Float64).alias("amount"),
        (pl.col("units") % 10 == 0).cast(pl.Float64).alias("amount is round"),
        pl.col("quoted").is_null().cast(pl.Float64).alias("quote is empty"),
        (pl.col("units") / pl.col("quoted")).alias("amount against quote"),
        pl.col("parent").is_null().cast(pl.Float64).alias("parent is empty"),
        (pl.col("at") % 86_400).alias("time of day"),
        (pl.col("at") // 86_400 % 7).alias("day of the week"),
        (pl.col("at") % 60).alias("second"),
        (pl.col("at") % 1).alias("part of a second"),
    )


def rank_score(values: pl.Series, attack: pl.Series) -> float:
    """Return how well one number separates the two sides, in whichever direction works."""
    # An empty value counts as the smallest one.
    ranks = values.fill_null(-1).fill_nan(-1).rank("average")
    bad, good = int(attack.sum()), int((~attack).sum())
    total = float(ranks.filter(attack).sum())
    chance = (total - bad * (bad + 1) / 2) / (bad * good)
    return max(chance, 1 - chance)


def _has(payments: pl.DataFrame, name: str) -> dict[str, float]:
    """Return the share of payments that use each word or value of a field."""
    if name in TEXTS:
        words = payments.select(pl.col(name).str.to_lowercase().str.extract_all(WORD))[name]
        words = words.list.unique().explode().drop_nulls()
    else:
        words = payments[name].drop_nulls()
    counts = words.value_counts(name="n")
    return {word: n / len(payments) for word, n in counts.rows()}


def word_scores(attack: pl.DataFrame, honest: pl.DataFrame) -> dict[str, float]:
    """Return how well the best single word or value of each field separates the two sides."""
    found = {}
    for name in (*TEXTS, *NAMES):
        bad, good = _has(attack, name), _has(honest, name)
        shares = [(w, bad.get(w, 0.0), good.get(w, 0.0)) for w in bad.keys() | good.keys()]
        usable = [(abs(b - g), w) for w, b, g in shares if max(b, g) >= FEWEST]
        if usable:
            gap, word = max(usable)
            found[f'{name} has "{word}"'] = 0.5 + gap / 2
    return found


def single_field_scores(attack: pl.DataFrame, honest: pl.DataFrame) -> dict[str, float]:
    """Score every field on its own, the most telling one first."""
    both = pl.concat([attack, honest])
    side = pl.Series([True] * len(attack) + [False] * len(honest))
    numbers = number_fields(both)
    scores = {name: rank_score(numbers[name], side) for name in numbers.columns}
    scores |= word_scores(attack, honest)
    return dict(sorted(scores.items(), key=lambda item: -item[1]))
