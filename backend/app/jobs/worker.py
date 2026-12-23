"""Runs jobs from the queue. Any number of workers can run at once.

A worker that dies loses nothing: its lease expires and another worker takes the job. Nothing happens twice either:
the handler's changes and the job's completion are one transaction, which only commits while the lease is still held.
"""

import logging
import random
import threading
import time
import traceback
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import psycopg
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.core.db import get_sessionmaker
from app.core.errors import AppError
from app.core.logging import request_id_var
from app.core.metrics import observe_job
from app.jobs import handlers  # noqa: F401  (registers every handler)
from app.jobs.cleanup import clean_up
from app.jobs.queue import HANDLERS
from app.models import Job

logger = logging.getLogger(__name__)

POLL_SECONDS = 1
LEASE = timedelta(seconds=60)
HEARTBEAT_SECONDS = 20
MAX_ATTEMPTS = 6
FIRST_RETRY_SECONDS = 30
CLEAN_UP_SECONDS = 24 * 60 * 60

_APP_FOLDER = Path(__file__).parents[1]


class UnknownJobType(Exception):
    pass


class LeaseLost(Exception):
    """Another worker has the job now. Raised to roll back this worker's changes."""


def run_worker(stop: threading.Event) -> None:
    """Runs jobs until `stop` is set. The job that is running then is finished first."""
    logger.info("worker started", extra={"job_types": sorted(HANDLERS)})
    next_clean_up = time.monotonic()
    while not stop.is_set():
        found = False
        try:
            found = run_next_job()
            if time.monotonic() >= next_clean_up:
                # Set first, so a failing clean-up waits for the next day instead of holding up the jobs.
                next_clean_up = time.monotonic() + CLEAN_UP_SECONDS
                clean_up()
        except Exception as error:
            # Usually the database is away. The worker outlives that, and an unfinished job's lease expires.
            logger.error("worker error", extra={"error": describe(error)})
        if not found:
            stop.wait(POLL_SECONDS)
    logger.info("worker stopped")


def run_next_job() -> bool:
    """Returns False when no job is due."""
    job = _claim()
    if job is None:
        return False
    if job.lease_id is not None:
        # Audit events written by the job carry its id, as those of a request carry the request's.
        token = request_id_var.set(job.id.hex)
        try:
            _run(job, job.lease_id)
        finally:
            request_id_var.reset(token)
    return True


def _claim() -> Job | None:
    """Leases the next due job. A job that has used up its attempts by killing workers comes back without a lease."""
    with get_sessionmaker().begin() as session:
        job = session.scalar(
            select(Job)
            .where(
                or_(
                    and_(Job.status == "queued", Job.run_after <= func.now()),
                    and_(Job.status == "running", Job.leased_until < func.now()),
                )
            )
            # Webhooks last: a slow receiver holds the worker for 10 seconds, and imports and matching must not wait.
            .order_by(Job.type == "deliver_webhook", Job.run_after)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return None
        context = {"job_id": job.id, "job_type": job.type, "attempt": job.attempts}
        if job.status == "running":
            logger.warning("job lost its worker", extra=context)
        if job.attempts >= MAX_ATTEMPTS:
            job.status = "dead"
            job.lease_id = None
            job.leased_until = None
            job.finished_at = func.now()
            job.last_error = "WorkerLost: the worker stopped during the last attempt"
            logger.error("job is dead", extra={**context, "error": job.last_error})
        else:
            job.status = "running"
            job.attempts += 1
            job.lease_id = uuid.uuid4()
            job.leased_until = func.now() + LEASE
        return job


def _run(job: Job, lease_id: uuid.UUID) -> None:
    context = {"job_id": job.id, "job_type": job.type, "attempt": job.attempts}
    started = time.perf_counter()
    try:
        with get_sessionmaker().begin() as session:
            with _heartbeat(job.id, lease_id):
                run = HANDLERS.get(job.type)
                if run is None:
                    raise UnknownJobType("this worker has no handler for the job type")
                run(session, job.payload)
            # From here the updated row stays locked until the commit, so no other worker can take the job.
            completed = session.scalar(
                update(Job)
                .where(Job.id == job.id, Job.lease_id == lease_id)
                .values(
                    status="done",
                    lease_id=None,
                    leased_until=None,
                    last_error=None,
                    finished_at=func.clock_timestamp(),
                )
                .returning(Job.id)
            )
            if completed is None:
                raise LeaseLost
    except LeaseLost:
        logger.warning("job lease lost, changes rolled back", extra=context)
    except Exception as error:
        observe_job(job.type, time.perf_counter() - started, ok=False)
        _record_failure(job, lease_id, error)
    else:
        observe_job(job.type, time.perf_counter() - started, ok=True)
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        logger.info("job done", extra={**context, "duration_ms": duration_ms})


def _record_failure(job: Job, lease_id: uuid.UUID, error: Exception) -> None:
    dead = job.attempts >= MAX_ATTEMPTS
    # 30 s, 1 min, 2 min ... The jitter keeps jobs that failed together from returning together.
    delay = FIRST_RETRY_SECONDS * 2 ** (job.attempts - 1) * random.uniform(0.75, 1.25)  # noqa: S311
    logger.log(
        logging.ERROR if dead else logging.WARNING,
        "job is dead" if dead else "job failed, will retry",
        extra={
            "job_id": job.id,
            "job_type": job.type,
            "attempt": job.attempts,
            "error": describe(error),
            # Code locations only. The usual traceback ends with the message, which can hold personal data.
            "trace": "".join(traceback.format_tb(error.__traceback__)),
        },
    )
    with get_sessionmaker().begin() as session:
        session.execute(
            update(Job)
            .where(Job.id == job.id, Job.lease_id == lease_id)
            .values(
                status="dead" if dead else "queued",
                run_after=Job.run_after if dead else func.now() + timedelta(seconds=delay),
                lease_id=None,
                leased_until=None,
                last_error=describe(error),
                finished_at=func.now() if dead else None,
            )
        )


@contextmanager
def _heartbeat(job_id: uuid.UUID, lease_id: uuid.UUID) -> Iterator[None]:
    """Extends the lease while a long job runs."""
    finished = threading.Event()

    def beat() -> None:
        while not finished.wait(HEARTBEAT_SECONDS):
            try:
                with get_sessionmaker().begin() as session:
                    renewed = session.scalar(
                        update(Job)
                        .where(Job.id == job_id, Job.lease_id == lease_id)
                        .values(leased_until=func.now() + LEASE)
                        .returning(Job.id)
                    )
            except SQLAlchemyError as error:
                logger.warning("job heartbeat failed", extra={"job_id": job_id, "error": describe(error)})
                continue
            if renewed is None:
                return

    threading.Thread(target=beat, name="job-heartbeat", daemon=True).start()
    try:
        yield
    finally:
        finished.set()


def describe(error: Exception) -> str:
    """The error's type, a safe detail and its place in our code. Exception messages can quote names or notes."""
    detail = ""
    if isinstance(error, AppError):
        detail = f": {error.code}"
    elif isinstance(error, UnknownJobType):
        detail = f": {error}"
    elif isinstance(error, DBAPIError) and isinstance(error.orig, psycopg.Error):
        parts = (error.orig.sqlstate, error.orig.diag.constraint_name)
        detail = "".join(f" {part}" for part in parts if part)
    frames = traceback.extract_tb(error.__traceback__)
    ours = [frame for frame in frames if Path(frame.filename).is_relative_to(_APP_FOLDER)]
    place = f" ({Path(ours[-1].filename).name}:{ours[-1].lineno})" if ours else ""
    return f"{type(error).__name__}{detail}{place}"
