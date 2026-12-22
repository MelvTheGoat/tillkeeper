"""Small helpers for numbers that we publish."""

from math import sqrt


def share(part: int, whole: int) -> dict[str, float | int]:
    """Return a share with its 95% range, by Wilson's method. It also works near 0 and 1."""
    if whole == 0:
        return {"of": 0}
    z, p = 1.959964, part / whole
    middle = (p + z * z / (2 * whole)) / (1 + z * z / whole)
    wide = z * sqrt(p * (1 - p) / whole + z * z / (4 * whole * whole)) / (1 + z * z / whole)
    return {
        "share": round(p, 4),
        "low": round(max(0.0, middle - wide), 4),
        "high": round(min(1.0, middle + wide), 4),
        "of": whole,
    }
