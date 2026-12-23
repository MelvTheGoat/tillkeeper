"""Logs that never show what somebody typed.

The text of an error often repeats the value that caused it: a name, a note, a wallet address. So
our logs keep the type of an error and the lines of code that led to it, and leave its text out.
"""

import copy
import logging
import logging.config
import traceback
from collections.abc import Iterator
from types import TracebackType
from typing import Any

type _ErrorInfo = (
    tuple[type[BaseException], BaseException, TracebackType | None] | tuple[None, None, None]
)


class NoValues(logging.Formatter):
    """Writes errors without their text."""

    def format(self, record: logging.LogRecord) -> str:
        """Write one entry. Python's own message about a failed task also repeats the error."""
        record = copy.copy(record)
        record.exc_text = None  # Another log may have written the whole error, and left it here.
        if record.name == "asyncio":
            record.msg, record.args = record.getMessage().partition("\n")[0], None
        return super().format(record)

    def formatException(self, ei: _ErrorInfo) -> str:
        """Write the types of an error and its causes, and where they happened."""
        return "".join(_lines(ei[1], set())).rstrip()


def _lines(error: BaseException | None, seen: set[int]) -> Iterator[str]:
    if error is None or id(error) in seen:
        return
    seen.add(id(error))
    yield from _lines(error.__cause__ or error.__context__, seen)
    if isinstance(error, BaseExceptionGroup):
        for one in error.exceptions:
            yield from _lines(one, seen)
    yield from traceback.format_tb(error.__traceback__)
    kind = type(error)
    yield f"{kind.__module__}.{kind.__qualname__} (its text is left out)\n"


SETUP: dict[str, Any] = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "quiet": {"()": NoValues, "format": "%(asctime)s %(levelname)s %(message)s"},
    },
    "handlers": {"out": {"class": "logging.StreamHandler", "formatter": "quiet"}},
    "root": {"handlers": ["out"], "level": "INFO"},
    "loggers": {
        # The web server brings handlers of its own, which would write the whole error.
        "uvicorn": {"handlers": [], "level": "INFO", "propagate": True},
        "uvicorn.access": {"handlers": [], "propagate": True},
        # It writes a line for each request.
        "httpx": {"level": "WARNING"},
    },
}
"""For `logging.config`."""


def keep_quiet() -> None:
    """Write all logs of this process like this."""
    logging.config.dictConfig(SETUP)
