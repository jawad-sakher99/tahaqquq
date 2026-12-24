"""The worker: leases, crashes, retries, outages, clean-up and the operator commands."""

import os
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import func, make_url, select, update
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker
from app.jobs import admin, cleanup, worker
from app.jobs.queue import HANDLERS, enqueue
from app.models import (
    Allocation,
    ApiKey,
    EmailToken,
    IdempotencyKey,
    Job,
    Organisation,
    RateLimit,
    WebhookDelivery,
    WebhookEndpoint,
)
from tests.factories import Factory

BACKEND = Path(__file__).parents[2]
LIMIT_SECONDS = 15


class Killed(BaseException):
    """Stands for a worker process that disappears: no error handler of the worker may see it."""


@pytest.fixture
def register(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[str, Callable[[Session, dict[str, Any]], None]], None]:
    def add(job_type: str, function: Callable[[Session, dict[str, Any]], None]) -> None:
        monkeypatch.setitem(HANDLERS, job_type, function)

    return add


Register = Callable[[str, Callable[[Session, dict[str, Any]], None]], None]


def add_job(db: Session, job_type: str = "test", **payload: Any) -> uuid.UUID:
    job = enqueue(db, job_type, payload)
    db.commit()
    return job.id


def read(job_id: uuid.UUID) -> Job:
    with get_sessionmaker()() as session:
        return session.get_one(Job, job_id)


def change(job_id: uuid.UUID, **values: Any) -> None:
    with get_sessionmaker().begin() as session:
        session.execute(update(Job).where(Job.id == job_id).values(**values))


def expire_lease(job_id: uuid.UUID) -> None:
    change(job_id, leased_until=func.now() - timedelta(seconds=1))


def make_due(job_id: uuid.UUID) -> None:
    change(job_id, run_after=func.now() - timedelta(seconds=1))


def names() -> list[str]:
    with get_sessionmaker()() as session:
        return list(session.scalars(select(Organisation.name).order_by(Organisation.name)))


def wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + LIMIT_SECONDS
    while not condition():
        assert time.monotonic() < deadline, "waited too long"
        time.sleep(0.02)


def in_threads(count: int, function: Callable[[], None]) -> None:
    barrier = threading.Barrier(count)
    errors: list[BaseException] = []

    def run() -> None:
        try:
            barrier.wait(LIMIT_SECONDS)
            function()
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=run, daemon=True) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(LIMIT_SECONDS)
    assert not any(thread.is_alive() for thread in threads)
    assert errors == []


@contextmanager
def running_worker() -> Iterator[threading.Event]:
    stop = threading.Event()
    thread = threading.Thread(target=worker.run_worker, args=(stop,), daemon=True)
    thread.start()
    try:
        yield stop
    finally:
        stop.set()
        thread.join(LIMIT_SECONDS)
        assert not thread.is_alive()


def child(code: str) -> subprocess.Popen[str]:
    """A worker process of its own, on this run's database."""
    return subprocess.Popen(
        [sys.executable, "-c", code], cwd=BACKEND, stdout=subprocess.PIPE, text=True, env=os.environ.copy()
    )


# Crashes

SLOW_CHILD = """
import time
from app.jobs import worker
from app.jobs.queue import handler
from app.models import Organisation

@handler("test")
def slow(session, payload):
    session.add(Organisation(name="work"))
    session.flush()
    print("working", flush=True)
    time.sleep(60)

worker.run_next_job()
"""


def test_killing_the_worker_process_mid_job_loses_nothing_and_does_nothing_twice(
    db: Session, register: Register
) -> None:
    job_id = add_job(db)
    process = child(SLOW_CHILD)
    try:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "working"
        process.kill()
        process.wait(LIMIT_SECONDS)
    finally:
        process.kill()
        process.communicate()

    assert names() == []
    assert read(job_id).status == "running"
    register("test", lambda session, _: session.add(Organisation(name="work")))
    assert not worker.run_next_job(), "the lease of the dead worker has not ended yet"

    expire_lease(job_id)
    assert worker.run_next_job()
    assert not worker.run_next_job()
    assert names() == ["work"]
    job = read(job_id)
    assert (job.status, job.attempts, job.lease_id, job.leased_until) == ("done", 2, None, None)


DYING_MATCHER = """
import os
from app.jobs import worker
from app.services import matching

# The last step of a matching run: every confirmation is written and not yet committed.
matching.publish_change = lambda *_: os._exit(9)
while worker.run_next_job():
    pass
"""


def test_a_worker_killed_at_the_end_of_matching_confirms_no_money_twice(
    db: Session, client: TestClient, make: Factory, run_jobs: Callable[[], int]
) -> None:
    organisation = make.organisation()
    owner = make.caller(client, make.member(organisation))
    base = f"/organisations/{organisation.id}"
    assert owner.post(f"{base}/sample-data").status_code == 201

    process = child(DYING_MATCHER)
    process.communicate(timeout=LIMIT_SECONDS)
    assert process.returncode == 9
    assert db.scalar(select(func.count()).select_from(Allocation)) == 0
    [lost] = db.scalars(select(Job.id).where(Job.status == "running"))
    db.commit()

    expire_lease(lost)
    run_jobs()
    assert owner.get(f"{base}/dashboard").json()["totals"]["collected"] == "30.000"
    assert db.scalar(select(func.count()).select_from(Allocation)) == 2
    assert owner.get(f"{base}/audit-events/verify").json()["intact"] is True


def test_a_job_that_kills_its_worker_is_dead_after_six_attempts(db: Session, register: Register) -> None:
    runs = 0

    def deadly(session: Session, _: dict[str, Any]) -> None:
        nonlocal runs
        runs += 1
        session.add(Organisation(name="work"))
        session.flush()
        raise Killed

    register("test", deadly)
    job_id = add_job(db)
    for _ in range(6):
        with pytest.raises(Killed):
            worker.run_next_job()
        assert read(job_id).status == "running"
        expire_lease(job_id)

    assert worker.run_next_job()
    assert not worker.run_next_job()
    job = read(job_id)
    assert (runs, job.status, job.attempts, job.lease_id) == (6, "dead", 6, None)
    assert job.finished_at is not None
    assert (job.last_error or "").startswith("WorkerLost")
    assert names() == []


# Leases


def test_a_worker_that_lost_its_lease_changes_nothing(db: Session, register: Register) -> None:
    thief = uuid.uuid4()

    def robbed(session: Session, _: dict[str, Any]) -> None:
        session.add(Organisation(name="work"))
        change(job_id, lease_id=thief)

    register("test", robbed)
    job_id = add_job(db)
    worker.run_next_job()
    job = read(job_id)
    assert names() == []
    assert (job.status, job.lease_id, job.last_error) == ("running", thief, None)


def test_a_failure_after_the_lease_was_lost_does_not_touch_the_new_owners_job(
    db: Session, register: Register
) -> None:
    thief = uuid.uuid4()

    def robbed(_: Session, __: dict[str, Any]) -> None:
        change(job_id, lease_id=thief)
        raise ValueError

    register("test", robbed)
    job_id = add_job(db)
    worker.run_next_job()
    job = read(job_id)
    assert (job.status, job.lease_id, job.last_error) == ("running", thief, None)


def test_a_slow_worker_and_its_replacement_apply_the_job_once(db: Session, register: Register) -> None:
    started, release = threading.Event(), threading.Event()
    runs: list[str] = []

    def work(session: Session, _: dict[str, Any]) -> None:
        name = "replacement" if runs else "slow"
        runs.append(name)
        session.add(Organisation(name=name))
        if name == "slow":
            session.flush()
            started.set()
            assert release.wait(LIMIT_SECONDS)

    register("test", work)
    job_id = add_job(db)
    slow = threading.Thread(target=worker.run_next_job, daemon=True)
    slow.start()
    assert started.wait(LIMIT_SECONDS)
    expire_lease(job_id)
    assert worker.run_next_job()
    release.set()
    slow.join(LIMIT_SECONDS)
    assert not slow.is_alive()
    assert runs == ["slow", "replacement"]
    assert names() == ["replacement"]
    assert read(job_id).status == "done"


def test_many_workers_run_every_job_exactly_once(db: Session, register: Register) -> None:
    runs: Counter[str] = Counter()

    def work(session: Session, payload: dict[str, Any]) -> None:
        runs[payload["name"]] += 1
        session.add(Organisation(name=payload["name"]))
        session.flush()
        time.sleep(0.01)

    register("test", work)
    expected = [f"{number:02}" for number in range(30)]
    for name in expected:
        enqueue(db, "test", {"name": name})
    db.commit()

    def drain() -> None:
        while worker.run_next_job():
            pass

    in_threads(8, drain)
    assert runs == Counter(expected)
    assert names() == expected
    assert set(db.scalars(select(Job.attempts))) == {1}


def test_one_job_is_given_to_one_of_many_workers(db: Session) -> None:
    add_job(db)
    claimed: list[Job | None] = []
    in_threads(10, lambda: claimed.append(worker._claim()))
    assert sum(job is not None for job in claimed) == 1


def test_the_heartbeat_extends_the_lease_of_a_long_job(
    db: Session, register: Register, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker, "HEARTBEAT_SECONDS", 0.05)

    def long(_: Session, __: dict[str, Any]) -> None:
        change(job_id, leased_until=func.now() + timedelta(seconds=5))
        wait_until(lambda: _seconds_left(job_id) > 50)

    register("test", long)
    job_id = add_job(db)
    worker.run_next_job()
    assert read(job_id).status == "done"


def _seconds_left(job_id: uuid.UUID) -> float:
    until = read(job_id).leased_until
    assert until is not None
    return (until - datetime.now(UTC)).total_seconds()


def test_the_heartbeat_never_extends_another_workers_lease(
    db: Session, register: Register, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker, "HEARTBEAT_SECONDS", 0.02)
    until = datetime.now(UTC) + timedelta(seconds=30)

    def robbed(_: Session, __: dict[str, Any]) -> None:
        change(job_id, lease_id=uuid.uuid4(), leased_until=until)
        time.sleep(0.3)

    register("test", robbed)
    job_id = add_job(db)
    worker.run_next_job()
    assert read(job_id).leased_until == until


# Failures


def test_failed_jobs_return_after_growing_pauses_and_end_dead(db: Session, register: Register) -> None:
    def failing(session: Session, _: dict[str, Any]) -> None:
        session.add(Organisation(name="work"))
        session.flush()
        raise ValueError("Lina Testwell 0790000000")

    register("test", failing)
    job_id = add_job(db)
    for attempt in range(1, 6):
        before = datetime.now(UTC)
        assert worker.run_next_job()
        job = read(job_id)
        assert (job.status, job.attempts, job.lease_id, job.finished_at) == ("queued", attempt, None, None)
        pause = (job.run_after - before).total_seconds()
        planned = 30 * 2 ** (attempt - 1)
        assert planned * 0.75 - 1 <= pause <= planned * 1.25 + 5
        assert not worker.run_next_job(), "it must wait for its time"
        make_due(job_id)

    assert worker.run_next_job()
    job = read(job_id)
    assert (job.status, job.attempts) == ("dead", 6)
    assert job.finished_at is not None
    make_due(job_id)
    assert not worker.run_next_job()
    assert names() == []
    assert (job.last_error or "").startswith("ValueError")
    assert "Lina" not in (job.last_error or "")


def test_a_database_error_is_recorded_without_the_rejected_values(db: Session, register: Register) -> None:
    def failing(session: Session, _: dict[str, Any]) -> None:
        same = uuid.uuid4()
        session.add(Organisation(id=same, name="Lina Testwell"))
        session.flush()
        session.expunge_all()
        session.add(Organisation(id=same, name="Lina Testwell"))
        session.flush()

    register("test", failing)
    job_id = add_job(db)
    worker.run_next_job()
    error = read(job_id).last_error or ""
    assert error.startswith("IntegrityError 23505 pk_organisations")
    assert "Lina" not in error


def test_a_job_type_without_a_handler_is_kept_for_a_retry(db: Session) -> None:
    job_id = add_job(db, "from_a_newer_version")
    worker.run_next_job()
    job = read(job_id)
    assert job.status == "queued"
    assert (job.last_error or "").startswith("UnknownJobType")


def test_a_job_enqueued_in_a_rolled_back_change_never_exists(db: Session) -> None:
    enqueue(db, "test", {})
    db.flush()
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Job)) == 0


# The loop


def test_webhooks_run_after_every_other_job(db: Session, register: Register) -> None:
    order: list[str] = []
    register("deliver_webhook", lambda _, payload: order.append(payload["name"]))
    register("test", lambda _, payload: order.append(payload["name"]))
    now = datetime.now(UTC)
    for name, job_type, age in (
        ("webhook 1", "deliver_webhook", 90),
        ("webhook 2", "deliver_webhook", 80),
        ("job 1", "test", 20),
        ("job 2", "test", 10),
    ):
        enqueue(db, job_type, {"name": name}, run_after=now - timedelta(seconds=age))
    db.commit()
    while worker.run_next_job():
        pass
    assert order == ["job 1", "job 2", "webhook 1", "webhook 2"]


def test_stopping_finishes_the_running_job_and_starts_no_other(db: Session, register: Register) -> None:
    started, release = threading.Event(), threading.Event()

    def work(session: Session, payload: dict[str, Any]) -> None:
        started.set()
        assert release.wait(LIMIT_SECONDS)
        session.add(Organisation(name=payload["name"]))

    register("test", work)
    enqueue(db, "test", {"name": "first"}, run_after=datetime.now(UTC) - timedelta(minutes=1))
    enqueue(db, "test", {"name": "second"})
    db.commit()
    with running_worker() as stop:
        assert started.wait(LIMIT_SECONDS)
        stop.set()
        release.set()
    assert names() == ["first"]
    assert sorted(db.scalars(select(Job.status))) == ["done", "queued"]


def test_a_failing_clean_up_does_not_stop_the_jobs(
    db: Session, register: Register, monkeypatch: pytest.MonkeyPatch
) -> None:
    tries: list[int] = []

    def broken() -> None:
        tries.append(1)
        raise RuntimeError

    monkeypatch.setattr(worker, "clean_up", broken)
    monkeypatch.setattr(worker, "POLL_SECONDS", 0.01)
    register("test", lambda *_: None)
    with running_worker():
        wait_until(lambda: bool(tries))
        job_id = add_job(db)
        wait_until(lambda: read(job_id).status == "done")
    assert len(tries) == 1


@contextmanager
def database_outage() -> Iterator[None]:
    """Every connection to this run's own database ends, and new ones are refused."""
    url = make_url(os.environ["DATABASE_URL"])
    name = url.database
    assert name is not None and name.startswith("test_")
    dsn = url.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False)
    allow = sql.SQL("ALTER DATABASE {} WITH ALLOW_CONNECTIONS {}")
    with psycopg.connect(dsn, autocommit=True) as server:
        server.execute(allow.format(sql.Identifier(name), sql.SQL("false")))
        try:
            server.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s", (name,)
            )
            yield
        finally:
            server.execute(allow.format(sql.Identifier(name), sql.SQL("true")))


def test_the_worker_outlives_a_database_outage_during_a_job(
    db: Session, register: Register, monkeypatch: pytest.MonkeyPatch
) -> None:
    started, release = threading.Event(), threading.Event()
    errors: list[Exception] = []
    run_next_job = worker.run_next_job

    def counted() -> bool:
        try:
            return run_next_job()
        except Exception as error:
            errors.append(error)
            raise

    def work(session: Session, _: dict[str, Any]) -> None:
        session.add(Organisation(name="work"))
        session.flush()
        if not started.is_set():
            started.set()
            assert release.wait(LIMIT_SECONDS)

    monkeypatch.setattr(worker, "run_next_job", counted)
    monkeypatch.setattr(worker, "POLL_SECONDS", 0.02)
    register("test", work)
    job_id = add_job(db)
    with running_worker():
        assert started.wait(LIMIT_SECONDS)
        with database_outage():
            release.set()
            wait_until(lambda: len(errors) >= 3)
        assert names() == []
        expire_lease(job_id)
        wait_until(lambda: read(job_id).status == "done")
        assert names() == ["work"]
        later = add_job(db)
        wait_until(lambda: read(later).status == "done")


# Clean-up and operator commands


def test_the_clean_up_deletes_only_what_is_old_and_finished(db: Session, make: Factory) -> None:
    now = datetime.now(UTC)
    user = make.user()
    db.add_all(
        [
            Job(type="old done", payload={}, status="done", finished_at=now - timedelta(days=8)),
            Job(type="new done", payload={}, status="done", finished_at=now - timedelta(days=6)),
            Job(type="old dead", payload={}, status="dead", finished_at=now - timedelta(days=400)),
            Job(type="old queued", payload={}, run_after=now - timedelta(days=400)),
            RateLimit(key="old", window_start=now - timedelta(days=3), count=1),
            RateLimit(key="day", window_start=now - timedelta(hours=25), count=1),
            EmailToken(
                user_id=user.id,
                purpose="verify_email",
                token_hash="old",
                expires_at=now - timedelta(minutes=1),
            ),
            EmailToken(
                user_id=user.id,
                purpose="verify_email",
                token_hash="new",
                expires_at=now + timedelta(minutes=1),
            ),
        ]
    )
    db.commit()
    cleanup.clean_up()
    assert sorted(db.scalars(select(Job.type))) == ["new done", "old dead", "old queued"]
    assert list(db.scalars(select(RateLimit.key))) == ["day"]
    assert list(db.scalars(select(EmailToken.token_hash))) == ["new"]


def test_the_clean_up_deletes_old_webhook_deliveries_and_idempotency_keys(db: Session, make: Factory) -> None:
    now = datetime.now(UTC)
    organisation = make.organisation()
    endpoint = WebhookEndpoint(
        id=uuid.uuid4(), organisation_id=organisation.id, url="https://x", secret_encrypted="", events=[]
    )
    key = ApiKey(
        id=uuid.uuid4(), organisation_id=organisation.id, name="Shop", prefix="1", key_hash="", scopes=[]
    )
    db.add_all([endpoint, key])
    db.flush()

    def delivery(event: str, status: str, days: int, next_attempt_days: int | None = None) -> WebhookDelivery:
        return WebhookDelivery(
            organisation_id=organisation.id,
            endpoint_id=endpoint.id,
            event=event,
            payload={},
            status=status,
            created_at=now - timedelta(days=days),
            next_attempt_at=now - timedelta(days=next_attempt_days)
            if next_attempt_days is not None
            else None,
        )

    db.add_all(
        [
            delivery("old delivered", "delivered", 91),
            delivery("old failed", "failed", 91),
            delivery("lost long ago", "pending", 91, 91),
            delivery("old and sent again now", "pending", 91, 0),
            delivery("recent", "delivered", 89),
        ]
    )
    for name, days in (("old", 31), ("recent", 29)):
        db.add(
            IdempotencyKey(
                organisation_id=organisation.id,
                api_key_id=key.id,
                key=name,
                request_hash="",
                created_at=now - timedelta(days=days),
            )
        )
    db.commit()
    cleanup.clean_up()
    assert sorted(db.scalars(select(WebhookDelivery.event))) == ["old and sent again now", "recent"]
    assert list(db.scalars(select(IdempotencyKey.key))) == ["recent"]


def test_a_second_clean_up_at_the_same_time_leaves_at_once(db: Session) -> None:
    db.add(Job(type="old", payload={}, status="done", finished_at=datetime.now(UTC) - timedelta(days=8)))
    db.commit()
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended("clean-up", 0))))
    in_threads(1, cleanup.clean_up)
    db.commit()
    assert db.scalar(select(func.count()).select_from(Job)) == 1
    cleanup.clean_up()
    assert db.scalar(select(func.count()).select_from(Job)) == 0


def run_admin(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> None:
    monkeypatch.setattr(sys, "argv", ["admin", *arguments])
    admin.main()


def test_an_operator_can_list_and_retry_a_dead_job(
    db: Session, register: Register, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def failing(*_: Any) -> None:
        raise ValueError

    register("test", failing)
    job_id = add_job(db)
    change(job_id, attempts=5)
    worker.run_next_job()
    healthy = add_job(db, "healthy")

    run_admin(monkeypatch, "list-dead")
    listed = capsys.readouterr().out
    assert str(job_id) in listed
    assert "ValueError" in listed
    assert str(healthy) not in listed
    assert "1 dead jobs" in listed

    change(healthy, status="done", finished_at=func.now())
    run_admin(monkeypatch, "retry", str(job_id))
    job = read(job_id)
    assert (job.status, job.attempts, job.finished_at) == ("queued", 0, None)
    register("test", lambda *_: None)
    assert worker.run_next_job()
    assert read(job_id).status == "done"


@pytest.mark.parametrize("status", ["queued", "running", "done"])
def test_only_dead_jobs_can_be_retried(db: Session, monkeypatch: pytest.MonkeyPatch, status: str) -> None:
    job_id = add_job(db)
    change(job_id, status=status, attempts=3)
    with pytest.raises(SystemExit) as stopped:
        run_admin(monkeypatch, "retry", str(job_id))
    assert stopped.value.code not in (0, None)
    job = read(job_id)
    assert (job.status, job.attempts) == (status, 3)
