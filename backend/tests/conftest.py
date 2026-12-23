import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import make_url, text
from sqlalchemy.orm import Session

BACKEND = Path(__file__).parent.parent

# Each run gets its own database next to the configured one, so runs never see each other's data.
_server_url = make_url(
    os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://tahaqquq:tahaqquq@localhost:25432/tahaqquq")
)
_test_db = f"test_{uuid.uuid4().hex[:12]}"
os.environ["DATABASE_URL"] = _server_url.set(database=_test_db).render_as_string(hide_password=False)
os.environ["ENVIRONMENT"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-hs256"


def _admin(statement: str) -> None:
    dsn = _server_url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(sql.SQL(statement).format(sql.Identifier(_test_db)))  # type: ignore[arg-type]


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
        tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
        if tables:
            session.execute(text(f"TRUNCATE {tables} CASCADE"))
            session.commit()


@pytest.fixture
def client(db: Session) -> Iterator[TestClient]:
    from app.main import app

    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False) as test_client:
        yield test_client
