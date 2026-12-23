"""Prometheus metrics, served on their own port so the public API and the web proxy never reach them.

Labels hold only small fixed sets of values: never an organisation, a name, a code or a real path.
"""

import logging
import time
from collections.abc import Iterable
from functools import lru_cache
from typing import Literal

from prometheus_client import REGISTRY, Counter, Histogram, Info, start_http_server
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector
from sqlalchemy import Engine, NullPool, case, create_engine, extract, func, select
from sqlalchemy.exc import SQLAlchemyError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings
from app.models import Job

logger = logging.getLogger(__name__)

WebhookResult = Literal["delivered", "retry", "failed"]

APP = Info("tahaqquq_app", "Version, environment and role of this process")
HTTP_REQUESTS = Counter(
    "tahaqquq_http_requests_total", "HTTP requests by status class", ["method", "route", "status"]
)
HTTP_DURATION = Histogram(
    "tahaqquq_http_request_duration_seconds", "Time to answer an HTTP request", ["method", "route"]
)
JOB_DURATION = Histogram(
    "tahaqquq_job_duration_seconds",
    "Time the worker spent on one attempt of a job",
    ["type"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300),
)
JOB_FAILURES = Counter("tahaqquq_job_failures_total", "Job attempts that raised an error", ["type"])
IMPORT_DURATION = Histogram(
    "tahaqquq_import_duration_seconds",
    "Time to import one statement",
    buckets=(0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300),
)
IMPORT_ROWS = Counter("tahaqquq_import_rows_total", "Statement rows read by finished imports")
MATCHES = Counter("tahaqquq_matches_total", "Matching decisions", ["rule", "outcome"])
WEBHOOK_DELIVERIES = Counter("tahaqquq_webhook_deliveries_total", "Webhook delivery attempts", ["result"])
# A series that starts at zero lets Prometheus see the first failure as an increase.
for _result in ("delivered", "retry", "failed"):
    WEBHOOK_DELIVERIES.labels(_result)

_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}


def observe_job(job_type: str, seconds: float, ok: bool) -> None:
    JOB_DURATION.labels(job_type).observe(seconds)
    failures = JOB_FAILURES.labels(job_type)
    if not ok:
        failures.inc()


def observe_import(seconds: float, rows: int) -> None:
    IMPORT_DURATION.observe(seconds)
    IMPORT_ROWS.inc(rows)


def count_match(rule: str, outcome: str) -> None:
    MATCHES.labels(rule, outcome).inc()


def count_webhook(result: WebhookResult) -> None:
    """`retry` is a failed attempt that will be repeated, `failed` is the last one."""
    WEBHOOK_DELIVERIES.labels(result).inc()


def _route_template(scope: Scope) -> str:
    # scope["route"] knows only its own part of the path. FastAPI keeps the one with every router prefix here.
    route = scope.get("fastapi", {}).get("effective_route_context") or scope.get("route")
    return getattr(route, "path", "unmatched")


class MetricsMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500

        async def send_and_note_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_and_note_status)
        finally:
            # The caller chooses the method, so an invented one must not create a new series.
            method = scope["method"] if scope["method"] in _METHODS else "other"
            route = _route_template(scope)
            HTTP_REQUESTS.labels(method, route, f"{status // 100}xx").inc()
            HTTP_DURATION.labels(method, route).observe(time.perf_counter() - started)


@lru_cache
def _scrape_engine() -> Engine:
    """Its own connection and short timeouts: a scrape neither waits for the API's pool nor blocks it."""
    return create_engine(
        get_settings().database_url,
        poolclass=NullPool,
        connect_args={"connect_timeout": 2, "options": "-c timezone=UTC -c statement_timeout=2000"},
    )


class QueueCollector(Collector):
    """Reads the queue at scrape time, so the numbers stay right while the worker is stopped."""

    def describe(self) -> Iterable[GaugeMetricFamily]:
        # Without this, registering the collector would query the database.
        return []

    def collect(self) -> Iterable[GaugeMetricFamily]:
        # A running job whose lease ended is waiting again: its worker died.
        waiting_since = case(
            (Job.status == "queued", Job.run_after), (Job.status == "running", Job.leased_until)
        )
        # shortcut: dead jobs have no index, so this scans the table; add a partial index past a million jobs
        query = (
            select(Job.status, func.count(), extract("epoch", func.now() - func.min(waiting_since)))
            .where(Job.status != "done")
            .group_by(Job.status)
        )
        try:
            with _scrape_engine().connect() as connection:
                rows = connection.execute(query).all()
        except SQLAlchemyError as exc:
            logger.warning("queue metrics not readable", extra={"error": type(exc).__name__})
            yield GaugeMetricFamily("tahaqquq_database_up", "1 when the queue could be read", value=0)
            return
        yield GaugeMetricFamily("tahaqquq_database_up", "1 when the queue could be read", value=1)

        counts: dict[str, int] = {"queued": 0, "running": 0, "dead": 0}
        oldest = 0.0
        for job_status, count, waited in rows:
            counts[job_status] = count
            oldest = max(oldest, float(waited or 0))
        jobs = GaugeMetricFamily("tahaqquq_queue_jobs", "Unfinished jobs by status", labels=["status"])
        for status, count in counts.items():
            jobs.add_metric([status], count)
        yield jobs
        yield GaugeMetricFamily(
            "tahaqquq_queue_oldest_due_seconds", "How long the oldest due job has waited", value=oldest
        )


def start_metrics_server(
    port: int, *, process: Literal["api", "worker"], environment: str, version: str
) -> None:
    """Call once per process. Port 0 turns metrics off."""
    if port == 0:
        return
    APP.info({"process": process, "environment": environment, "version": version})
    REGISTRY.register(QueueCollector())
    start_http_server(port)
