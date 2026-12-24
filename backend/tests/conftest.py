import os
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from typing import TYPE_CHECKING

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import make_url, text
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from tests.factories import Factory

BACKEND = Path(__file__).parent.parent

# Each run gets its own database next to the configured one, so runs never see each other's data.
_server_url = make_url(
    os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://tahaqquq:tahaqquq@127.0.0.1:25432/tahaqquq")
)
_test_db = f"test_{uuid.uuid4().hex[:12]}"
os.environ["DATABASE_URL"] = _server_url.set(database=_test_db).render_as_string(hide_password=False)
os.environ["ENVIRONMENT"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-hs256"


def _admin(statement: str) -> None:
    dsn = _server_url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(sql.SQL(statement).format(sql.Identifier(_test_db)))


@pytest.fixture(scope="session")
def database() -> Iterator[None]:
    from alembic import command
    from alembic.config import Config

    from app.core.db import get_engine

    _admin("CREATE DATABASE {}")
    try:
        command.upgrade(Config(BACKEND / "alembic.ini"), "head")
        yield
    finally:
        get_engine().dispose()
        _admin("DROP DATABASE {} WITH (FORCE)")


@pytest.fixture
def db(database: None) -> Iterator[Session]:
    """A real session. Tests may commit; every table is emptied afterwards."""
    from app.core.db import get_sessionmaker
    from app.models import Base

    with get_sessionmaker()() as session:
        yield session
        session.rollback()
        # Much faster than TRUNCATE on small tables. This role skips the triggers, so the audit log can be emptied too.
        session.execute(text("SET LOCAL session_replication_role = replica"))
        for table in Base.metadata.sorted_tables:
            session.execute(table.delete())
        session.commit()


@pytest.fixture
def client(db: Session) -> Iterator[TestClient]:
    from app.main import app

    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def make(db: Session) -> "Factory":
    from tests.factories import Factory

    return Factory(db)


@pytest.fixture
def frozen_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rate limits count per clock minute or hour. Without this, a test that crosses into the next one starts at zero."""
    from app.services import rate_limit

    now = datetime.now(UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> "Clock":
            return cls.fromtimestamp(now.timestamp(), tz)

    monkeypatch.setattr(rate_limit, "datetime", Clock)


@pytest.fixture
def run_jobs(db: Session) -> Callable[[], int]:
    """Runs every job that is due, like the worker does, and returns how many there were."""
    from app.jobs.worker import run_next_job

    def run() -> int:
        count = 0
        while run_next_job():
            count += 1
        return count

    return run
