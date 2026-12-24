"""What leaves the API when something goes wrong: one error shape, nothing cached, nothing personal in the log."""

import io
import json
import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.api_defaults import MAX_BODY_BYTES
from app.core.config import get_settings
from app.core.db import get_session
from app.core.logging import JsonFormatter
from app.main import app, create_app
from app.models import Job
from app.services import invitations
from tests.factories import Factory
from tests.integration.access_routes import (
    CANARY,
    MAPPING,
    PAYER,
    PAYER_FILE,
    STATEMENT,
    TENANT_ROUTES,
    World,
)


@pytest.fixture
def client(db: Session) -> TestClient:
    return TestClient(app, base_url="https://testserver", raise_server_exceptions=False)


@pytest.fixture
def world(client: TestClient, make: Factory) -> World:
    return World(client, make)


@pytest.fixture
def log() -> Iterator[Callable[[], list[dict[str, Any]]]]:
    """The lines of the JSON log, without those of the test client."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.addHandler(handler)

    def lines() -> list[dict[str, Any]]:
        entries = [json.loads(line) for line in stream.getvalue().splitlines()]
        return [entry for entry in entries if not entry["logger"].startswith("http")]

    yield lines
    root.removeHandler(handler)


@pytest.fixture
def server(db: Session) -> Iterator[str]:
    """The real web server, which writes the errors that no handler caught to the log."""
    instance = uvicorn.Server(uvicorn.Config(app, port=0, lifespan="off", log_config=None, ws="none"))
    thread = threading.Thread(target=instance.run, daemon=True)
    thread.start()
    end = time.monotonic() + 10
    while not instance.started and time.monotonic() < end:
        time.sleep(0.01)
    assert instance.started
    yield f"http://127.0.0.1:{instance.servers[0].sockets[0].getsockname()[1]}"
    instance.should_exit = True
    thread.join(10)
    assert not thread.is_alive()


@pytest.fixture
def broken_tables(db: Session) -> Iterator[None]:
    """New payers and bank rows fail with an error that quotes the row, like PostgreSQL does for a broken rule."""
    function = (
        "CREATE FUNCTION refuse_row() RETURNS trigger LANGUAGE plpgsql AS "
        "$$ BEGIN RAISE EXCEPTION 'refused %', NEW USING DETAIL = NEW::text; END $$"
    )
    db.execute(text(function))
    for table in ("payment_requests", "transactions"):
        trigger = f"CREATE TRIGGER refuse BEFORE INSERT ON {table} FOR EACH ROW EXECUTE FUNCTION refuse_row()"
        db.execute(text(trigger))
    db.commit()
    yield
    db.rollback()
    db.execute(text("DROP FUNCTION refuse_row CASCADE"))
    db.commit()


def assert_nothing_personal(content: str) -> None:
    assert CANARY.lower() not in content.lower()
    assert not re.search("791234567|797654321", content)
    assert "@example.com" not in content


def assert_error(response: Response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/json"
    error = response.json()["error"]
    assert response.json().keys() == {"error"}
    assert error.keys() == {"code", "message", "details", "request_id"}
    assert error["code"] == code
    assert error["message"]
    # Compared together, so one failure shows all that is missing.
    found = (
        response.headers.get("cache-control"),
        bool(error["request_id"]),
        response.headers.get("x-request-id"),
    )
    assert found == ("no-store", True, error["request_id"])


# The log


def test_a_database_error_leaves_no_personal_data_in_the_log(
    broken_tables_after_setup: World, server: str, log: Callable[[], list[dict[str, Any]]]
) -> None:
    world = broken_tables_after_setup
    owner = world.callers["owner"]
    cookies = "; ".join(f"{name}={value}" for name, value in owner._cookies.items())
    url = f"{server}/api/organisations/{world.organisation.id}/collections/{world.text('collection_id')}"
    # A connection for each call: the server closes it after a crash.
    headers = {"cookie": cookies, "x-csrf-token": "csrf"}
    one = httpx.post(f"{url}/payment-requests", json=PAYER, headers=headers)
    file = {"file": ("p.csv", PAYER_FILE)}
    many = httpx.post(f"{url}/payment-requests/import", files=file, headers=headers)
    failures = [entry for entry in log() if "exception" in entry]
    assert (one.status_code, many.status_code, len(failures)) == (500, 500, 2)
    for entry in failures:
        assert "RaiseException" in entry["exception"]
        assert "create_request" in entry["exception"] or "import_requests" in entry["exception"]
    assert_nothing_personal(json.dumps(log(), ensure_ascii=False))
    assert_nothing_personal(one.text + many.text)


def test_the_log_of_a_crash_can_be_found_with_the_id_in_the_answer(
    broken_tables_after_setup: World, server: str, log: Callable[[], list[dict[str, Any]]]
) -> None:
    world = broken_tables_after_setup
    cookies = "; ".join(f"{name}={value}" for name, value in world.callers["owner"]._cookies.items())
    url = f"{server}/api/organisations/{world.organisation.id}/collections/{world.text('collection_id')}"
    headers = {"cookie": cookies, "x-csrf-token": "csrf"}
    response = httpx.post(f"{url}/payment-requests", json=PAYER, headers=headers)
    [failure] = [entry for entry in log() if "exception" in entry]
    assert failure["request_id"]
    assert response.json()["error"]["request_id"] == failure["request_id"]


@pytest.fixture
def broken_tables_after_setup(world: World, broken_tables: None) -> World:
    return world


def test_a_database_error_in_a_job_leaves_no_personal_data(
    broken_tables_after_setup: World,
    run_jobs: Callable[[], int],
    db: Session,
    log: Callable[[], list[dict[str, Any]]],
) -> None:
    world = broken_tables_after_setup
    url = f"/organisations/{world.organisation.id}/imports/{world.text('import_id')}/start"
    assert world.callers["owner"].post(url, json={"mapping": MAPPING}).status_code == 200
    run_jobs()
    job = db.scalars(select(Job).where(Job.type == "run_import")).one()
    assert (job.status, job.attempts) == ("queued", 1)
    assert job.last_error
    assert_nothing_personal(job.last_error)
    assert_nothing_personal(json.dumps(log(), ensure_ascii=False))


def test_no_route_writes_personal_data_or_a_secret_to_the_log(
    client: TestClient,
    make: Factory,
    monkeypatch: pytest.MonkeyPatch,
    log: Callable[[], list[dict[str, Any]]],
) -> None:
    monkeypatch.setattr(invitations, "send_email", lambda *_: None)
    secrets: set[str] = set()
    for route in TENANT_ROUTES:
        world = World(client, make, empty=route.empty)
        response = route.call(world.callers["owner"], world)
        secrets |= set(re.findall(r'(?:/p/|"whsec_|"tq_)([\w-]{20,})', response.text))
        if not route.empty:
            client.get(f"/api/public/payments/{world.page_token}")
            client.post(f"/api/public/payments/{world.page_token}/claim")
    entries = log()
    assert len(entries) >= 3 * len(TENANT_ROUTES) - 2
    content = json.dumps(entries, ensure_ascii=False)
    assert_nothing_personal(content)
    assert len(secrets) >= 4
    assert not [secret for secret in secrets if secret in content]


# The answers


def test_every_error_has_one_shape(world: World, client: TestClient) -> None:
    owner, base = world.callers["owner"], f"/organisations/{world.organisation.id}"
    assert_error(client.get("/api/nothing/here"), 404, "not_found")
    assert_error(owner.get(f"{base}/collections/{world.organisation.id}"), 404, "not_found")
    assert_error(client.get("/api/auth/me"), 401, "unauthenticated")
    assert_error(client.put("/api/auth/me"), 405, "method_not_allowed")
    assert_error(owner.get(f"{base}/collections/not-an-id"), 422, "invalid_input")
    assert_error(owner.get(base.replace(str(world.organisation.id), "x")), 422, "invalid_input")
    broken = owner.post(f"{base}/collections", content=b"{", headers={"content-type": "application/json"})
    assert_error(broken, 422, "invalid_input")
    not_text = owner.post(
        f"{base}/collections", content=b"\xff", headers={"content-type": "application/json"}
    )
    assert_error(not_text, 400, "invalid_input")


def test_a_crash_has_the_same_shape(broken_tables_after_setup: World) -> None:
    world = broken_tables_after_setup
    url = f"/organisations/{world.organisation.id}/collections/{world.text('collection_id')}/payment-requests"
    assert_error(world.callers["owner"].post(url, json=PAYER), 500, "internal_error")


def test_a_crash_has_the_security_headers_of_single_service_hosting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise RuntimeError("no session")

    (tmp_path / "index.html").write_text("web app")
    monkeypatch.setattr(get_settings(), "static_dir", tmp_path)
    single = create_app()
    single.dependency_overrides[get_session] = broken
    browser = TestClient(single, base_url="https://testserver", raise_server_exceptions=False)
    good, crash = browser.get("/api/health/live"), browser.get("/api/health/ready")
    assert_error(crash, 500, "internal_error")
    for name in ("content-security-policy", "x-content-type-options", "referrer-policy", "x-robots-tag"):
        assert crash.headers.get(name) == good.headers[name], name


def test_a_connection_can_be_used_again_after_a_crash(broken_tables_after_setup: World, server: str) -> None:
    world = broken_tables_after_setup
    cookies = "; ".join(f"{name}={value}" for name, value in world.callers["owner"]._cookies.items())
    url = f"{server}/api/organisations/{world.organisation.id}/collections/{world.text('collection_id')}"
    with httpx.Client(headers={"cookie": cookies, "x-csrf-token": "csrf"}) as http:
        for _ in range(3):
            assert http.post(f"{url}/payment-requests", json=PAYER).status_code == 500
            assert http.get(url).status_code == 200


def _pieces(size: int) -> Iterator[bytes]:
    """Sent without Content-Length."""
    for start in range(0, size, 65536):
        yield b" " * min(65536, size - start)


@pytest.mark.parametrize("known_length", [True, False], ids=["with length", "without length"])
def test_a_body_over_six_megabytes_is_refused(known_length: bool, world: World, client: TestClient) -> None:
    def body(size: int) -> Any:
        return b" " * size if known_length else _pieces(size)

    json_type = {"content-type": "application/json"}
    for path in ("/api/auth/sign-in", "/api/auth/sign-up"):
        large = client.post(path, content=body(MAX_BODY_BYTES + 1), headers=json_type)
        assert_error(large, 413, "file_too_large")
        exact = client.post(path, content=body(MAX_BODY_BYTES), headers=json_type)
        assert_error(exact, 422, "invalid_input")

    form = {"content-type": "multipart/form-data; boundary=x"}
    base = f"/organisations/{world.organisation.id}"
    payers = f"{base}/collections/{world.text('collection_id')}/payment-requests/import"
    start = b'--x\r\ncontent-disposition: form-data; name="file"; filename="a.csv"\r\n\r\n'
    for path in (f"{base}/imports", payers):
        content = start + b"a" * MAX_BODY_BYTES + b"\r\n--x--\r\n"
        chunks = (content[i : i + 65536] for i in range(0, len(content), 65536))
        large = world.callers["owner"].post(path, content=content if known_length else chunks, headers=form)
        assert_error(large, 413, "file_too_large")


def test_a_large_body_is_refused_by_the_real_server_too(server: str) -> None:
    headers = {"content-type": "application/json"}
    response = httpx.post(f"{server}/api/auth/sign-in", content=_pieces(MAX_BODY_BYTES + 1), headers=headers)
    assert_error(response, 413, "file_too_large")


def test_no_answer_may_be_cached(world: World, client: TestClient) -> None:
    for route in TENANT_ROUTES:
        if not route.changes:
            response = route.call(world.callers["owner"], world)
            assert response.headers["cache-control"] == "no-store", route.id
    for path in ("config", "health/live", "auth/me", f"public/payments/{world.page_token}", "openapi.json"):
        assert client.get(f"/api/{path}").headers["cache-control"] == "no-store", path
    upload = world.callers["owner"].post(
        f"/organisations/{world.organisation.id}/imports", files={"file": ("s.csv", STATEMENT)}
    )
    assert (upload.status_code, upload.headers["cache-control"]) == (201, "no-store")
