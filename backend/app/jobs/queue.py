"""The job queue lives in PostgreSQL, so a job is saved in the same transaction as the change that needs it."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models import Job

Handler = Callable[[Session, dict[str, Any]], None]

HANDLERS: dict[str, Handler] = {}


def handler(job_type: str) -> Callable[[Handler], Handler]:
    """Registers the function that runs a job type. It may run twice, so it must be safe to repeat.

    The worker commits the function's work together with the job's completion. The function never commits.
    """

    def register(function: Handler) -> Handler:
        if job_type in HANDLERS:
            raise ValueError(f"two handlers for {job_type}")
        HANDLERS[job_type] = function
        return function

    return register


def enqueue(
    session: Session, job_type: str, payload: dict[str, Any], run_after: datetime | None = None
) -> Job:
    """Adds the job to the caller's transaction. The payload holds ids, never personal data or secrets."""
    job = Job(type=job_type, payload=payload, run_after=run_after or datetime.now(UTC))
    session.add(job)
    return job
