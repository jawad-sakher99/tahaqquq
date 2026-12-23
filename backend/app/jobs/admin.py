"""Operator commands for dead jobs: `python -m app.jobs.admin list-dead` and `python -m app.jobs.admin retry <id>`."""

import argparse
import sys
import uuid

from sqlalchemy import func, select, update

from app.core.db import get_sessionmaker
from app.models import Job


def list_dead() -> None:
    with get_sessionmaker()() as session:
        jobs = session.scalars(select(Job).where(Job.status == "dead").order_by(Job.finished_at)).all()
    for job in jobs:
        sys.stdout.write(f"{job.id}  {job.finished_at:%Y-%m-%d %H:%M} UTC  {job.type}  {job.last_error}\n")
    sys.stdout.write(f"{len(jobs)} dead jobs\n")


def retry(job_id: uuid.UUID) -> None:
    with get_sessionmaker().begin() as session:
        queued = session.scalar(
            update(Job)
            .where(Job.id == job_id, Job.status == "dead")
            .values(status="queued", attempts=0, run_after=func.now(), finished_at=None)
            .returning(Job.id)
        )
    if queued is None:
        sys.exit(f"No dead job has the id {job_id}.")
    sys.stdout.write(f"{job_id} is queued again.\n")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.jobs.admin")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list-dead", help="show the jobs that failed too often")
    commands.add_parser("retry", help="queue a dead job again").add_argument("id", type=uuid.UUID)
    arguments = parser.parse_args()
    if arguments.command == "retry":
        retry(arguments.id)
    else:
        list_dead()


if __name__ == "__main__":
    main()
