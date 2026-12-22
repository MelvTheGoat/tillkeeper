"""Numbers about the service, for Prometheus.

They are served on a port of their own, which should not be reachable from outside. No number names
an owner, an agent or a payee.
"""

import os
import tempfile
import time

from prometheus_client import (
    REGISTRY,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    start_http_server,
)
from prometheus_client.multiprocess import MultiProcessCollector
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from tillkeeper.contracts import Decision, Verdict

FOLDER = "PROMETHEUS_MULTIPROC_DIR"
"""The library reads this. Several API processes write their numbers into this folder."""

REQUESTS = Histogram(
    "tillkeeper_request_seconds",
    "Time to answer a request to the API",
    ["path", "status"],
    buckets=(0.005, 0.01, 0.02, 0.03, 0.05, 0.075, 0.1, 0.15, 0.25, 0.5, 1, 2.5, 10),
)
CHECKS = Counter("tillkeeper_checks", "Checked payments", ["answer", "scored_by"])
REASONS = Counter("tillkeeper_reasons", "Main reasons for a hold or a block", ["reason"])
MODEL_FAILED = Counter("tillkeeper_model_failures", "Checks where the risk model failed")
RAN = Gauge(
    "tillkeeper_job_last_run_timestamp_seconds",
    "When a job of the worker last finished without an error",
    ["work"],
    multiprocess_mode="mostrecent",
)


def ran(job: str) -> None:
    """Note that a job of the worker did its work."""
    RAN.labels(job).set(time.time())


def count(decision: Decision) -> None:
    """Count one new decision."""
    CHECKS.labels(decision.decision.value, decision.scored_by.value).inc()
    if decision.decision is not Verdict.ALLOW:
        REASONS.labels(decision.reasons[0].code.value).inc()


class Timed:
    """Measures every request. The path is the pattern, never an ID that somebody sent."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass the request on, and note how long it took and how it ended."""
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started, status = time.perf_counter(), 500

        async def note(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self._app(scope, receive, note)
        finally:
            path = getattr(scope.get("route"), "path", "other")
            REQUESTS.labels(path, str(status)).observe(time.perf_counter() - started)


def share_between_processes() -> None:
    """Prepare for several API processes. Call it before they start."""
    os.environ.setdefault(FOLDER, tempfile.mkdtemp(prefix="tillkeeper-metrics-"))


def serve(port: int, host: str = "0.0.0.0") -> None:  # noqa: S104 - for the monitoring network
    """Serve the numbers of this process, or of all API processes together."""
    registry = REGISTRY
    if FOLDER in os.environ:
        registry = CollectorRegistry()
        MultiProcessCollector(registry)  # type: ignore[no-untyped-call]
    start_http_server(port, host, registry)
