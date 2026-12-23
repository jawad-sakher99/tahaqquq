from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.main import app


def test_live_and_ready(client: TestClient) -> None:
    assert client.get("/api/health/live").json() == {"status": "ok"}
    assert client.get("/api/health/ready").json() == {"status": "ok"}


def test_ready_fails_without_database(client: TestClient) -> None:
    def broken_session() -> Session:
        return Session(create_engine("postgresql+psycopg://nobody@127.0.0.1:1/none"))

    app.dependency_overrides[get_session] = broken_session
    try:
        response = client.get("/api/health/ready")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "not_ready"
    assert client.get("/api/health/live").status_code == 200
