"""Nothing that somebody typed may end up in a log, not even when something breaks."""

import asyncio
import logging
import subprocess
import sys

import pytest
import uvicorn
from pydantic import TypeAdapter

from tillkeeper.quiet_log import SETUP, NoValues
from tillkeeper.service.__main__ import main

TYPED = "jane.doe@example.com"
SERVER = """
import sys, threading, time, urllib.error, urllib.request
import uvicorn
from fastapi import FastAPI
from pydantic import TypeAdapter
from tillkeeper.quiet_log import SETUP

app = FastAPI()

@app.get("/")
def broken():
    TypeAdapter(int).validate_python(sys.argv[1])

server = uvicorn.Server(uvicorn.Config(app, port=0, log_config=SETUP))
threading.Thread(target=server.run, daemon=True).start()
while not server.started:
    time.sleep(0.01)
port = server.servers[0].sockets[0].getsockname()[1]
try:
    urllib.request.urlopen(f"http://127.0.0.1:{port}/")
except urllib.error.HTTPError as error:
    print(error.code)
"""


def written(error: BaseException) -> str:
    """Return what the log shows about an error."""
    record = logging.LogRecord(
        "x", logging.ERROR, "", 0, "it broke", None, (type(error), error, error.__traceback__)
    )
    return NoValues().format(record)


def test_an_error_and_its_causes_are_written_without_their_text() -> None:
    try:
        try:
            TypeAdapter(int).validate_python(TYPED)
        except ValueError as cause:
            raise ExceptionGroup(TYPED, [KeyError(TYPED), OSError(TYPED)]) from cause
    except ExceptionGroup as error:
        text = written(error)
    assert TYPED not in text
    for expected in ("ValidationError", "KeyError", "OSError", "ExceptionGroup", "test_quiet_log"):
        assert expected in text
    assert text.index("ValidationError") < text.index("ExceptionGroup"), "the cause comes first"


async def _fail() -> None:
    raise ValueError(TYPED)


def test_a_task_that_nobody_waited_for_says_nothing_either(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def forget() -> None:
        task = asyncio.create_task(_fail())
        await asyncio.sleep(0)
        del task

    asyncio.run(forget())
    [record] = [r for r in caplog.records if r.name == "asyncio"]
    text = NoValues().format(record)
    assert "never retrieved" in text
    assert TYPED not in text


def test_the_web_server_does_not_write_it_either() -> None:
    done = subprocess.run(  # noqa: S603 - our own words
        [sys.executable, "-c", SERVER, TYPED],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    assert done.stdout.strip() == "500"
    assert "ValidationError" in done.stderr, "the place and the type are there"
    assert TYPED not in done.stderr


def test_the_service_starts_with_this_log(monkeypatch: pytest.MonkeyPatch) -> None:
    used = {}
    monkeypatch.setattr(uvicorn, "run", lambda *_, **settings: used.update(settings))
    monkeypatch.setattr("tillkeeper.service.__main__.keep_quiet", lambda: None)
    monkeypatch.setattr("sys.argv", ["service", "api"])
    for name in ("DATABASE_URL", "REDIS_URL"):
        monkeypatch.setenv(f"TILLKEEPER_{name}", "x")
    monkeypatch.setenv("TILLKEEPER_TOKEN_KEY_FILE", "/dev/null")
    monkeypatch.setattr("tillkeeper.service.config.read_key", lambda _: None)
    main()
    assert used["log_config"] is SETUP
