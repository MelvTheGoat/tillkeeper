"""Read payments in the formats of others, and turn them into our one payment request.

Each adapter only reads. The answer always comes from the same check. What a file or a message
says about itself is a claim of whoever wrote it, and an adapter never turns it into a fact.
"""

from collections.abc import Mapping
from typing import Any

type Fields = dict[str, Any]
"""The fields of a payment request, but without the owner and the agent. Those come from the key."""


class CannotRead(ValueError):
    """This is not a payment that we understand. The message says why, in plain words."""


def text_of(data: Mapping[str, Any], *path: str) -> str:
    """Return the text at this place in nested JSON."""
    found: Any = data
    for name in path:
        found = found.get(name) if isinstance(found, Mapping) else None
    if not isinstance(found, str) or not found.strip():
        raise CannotRead(f"{'.'.join(path)}: is missing")
    return found.strip()
