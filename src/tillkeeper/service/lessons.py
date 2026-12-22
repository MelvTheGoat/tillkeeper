"""Keep what the risk model saw, and match it later with what became of the payment.

A new model learns from the numbers of that moment, not from what we know today. They are the ones
that the live model used, so training and live use cannot drift apart.
"""

from array import array
from collections.abc import Sequence
from hashlib import blake2b

from tillkeeper.risk.features import NAMES

FEATURES_ID = blake2b(" ".join(NAMES).encode(), digest_size=6).hexdigest()
"""Changes with the list of numbers. We never mix numbers from two different lists."""


def pack(numbers: Sequence[Sequence[float]]) -> bytes:
    """Write rows of numbers without losing anything."""
    return b"".join(array("d", row).tobytes() for row in numbers)


def unpack(data: bytes) -> tuple[list[float], ...]:
    """Read them again."""
    flat = array("d")
    flat.frombytes(data)
    return tuple(list(flat[at : at + len(NAMES)]) for at in range(0, len(flat), len(NAMES)))
