"""The public demo: strangers share one account, so everything that is not allowed on purpose is closed."""

import re
import smtplib
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.importing.values import AMMAN
from app.jobs.cleanup import clean_up
from app.main import app
from app.models import Collection, Job, Organisation, PaymentRequest, StatementImport, User, UserSession
from app.services import demo, rate_limit
from app.services.email import send_email
from tests.factories import Caller, Factory

RunJobs = Callable[[], int]
BASE = f"/organisations/{demo.ORGANISATION_ID}"


class Mail:
    """Takes the place of the mail server."""

    sent: list[str]

    def __init__(self, *_: Any, **__: Any) -> None:
        pass

    def __enter__(self) -> "Mail":
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def send_message(self, message: Any) -> None:
        self.sent.append(message["To"])


@pytest.fixture(autouse=True)
def mail(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setattr(Mail, "sent", [], raising=False)
    monkeypatch.setattr(smtplib, "SMTP", Mail)
    return Mail.sent


@pytest.fixture
def demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "demo_mode", True)


@pytest.fixture
def visitor(
    demo_mode: None, db: Session, client: TestClient, make: Factory, run_jobs: RunJobs
) -> Iterator[Caller]:
    clean_up()
    run_jobs()
    yield make.caller(client, db.get_one(User, demo.USER_ID))


def changing_routes() -> list[tuple[str, str]]:
    return [
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
        if method.upper() not in ("GET", "HEAD", "OPTIONS")
    ]


def test_every_changing_route_outside_the_list_is_closed(
    demo_mode: None, client: TestClient, make: Factory
) -> None:
    """The caller is an owner, so nothing but the demo itself can refuse the call."""
    organisation = make.organisation()
    owner = make.caller(client, make.member(organisation))
    routes = changing_routes()
    assert len(routes) > 40
    assert set(routes) >= demo.ALLOWED_WRITES, "the list names a route that does not exist"
    wrong = []
    for method, route in routes:
        path = route.removeprefix("/api").replace("{organisation_id}", str(organisation.id))
        path = re.sub(r"\{\w+\}", lambda _: str(uuid.uuid4()), path)
        answer = owner.request(method, path)
        closed = answer.status_code == 403 and answer.json()["error"]["code"] == "demo_disabled"
        if closed == ((method, route) in demo.ALLOWED_WRITES):
            wrong.append((method, route, answer.status_code))
    assert wrong == []


def test_the_dangerous_routes_are_not_on_the_list() -> None:
    allowed = " ".join(path for _, path in demo.ALLOWED_WRITES)
    for word in (
        "sign-up",
        "sign-in",
        "password",
        "invitations",
        "members",
        "webhook",
        "api-key",
        "refund",
        "v1",
    ):
        assert word not in allowed


def test_the_same_routes_are_open_without_demo_mode(client: TestClient, make: Factory) -> None:
    organisation = make.organisation()
    owner = make.caller(client, make.member(organisation))
    renamed = owner.request("PATCH", f"/organisations/{organisation.id}", json={"name": "New name"})
    assert renamed.status_code == 200
    assert owner.get("/config").json() == {"demo_mode": False}


def test_nothing_is_mailed(
    client: TestClient, make: Factory, mail: list[str], monkeypatch: pytest.MonkeyPatch, run_jobs: RunJobs
) -> None:
    organisation = make.organisation()
    owner = make.caller(client, make.member(organisation))
    known = make.user().email

    def try_everything() -> None:
        account = {"email": "new@example.com", "password": "a long enough password", "language": "en"}
        client.post("/api/auth/sign-up", json=account)
        client.post("/api/auth/forgot-password", json={"email": known})
        invitation = {"email": "friend@example.com", "role": "viewer"}
        owner.post(f"/organisations/{organisation.id}/invitations", json=invitation)
        send_email("direct@example.com", "Subject", "Text")
        run_jobs()

    with monkeypatch.context() as patch:
        patch.setattr(get_settings(), "demo_mode", True)
        try_everything()
    assert mail == []
    try_everything()
    assert set(mail) == {"new@example.com", known, "friend@example.com", "direct@example.com"}


# Sign-in


def test_the_demo_sign_in_does_not_exist_elsewhere(client: TestClient, make: Factory) -> None:
    make._save(User(id=demo.USER_ID, email="demo@example.com", password_hash="none"))
    answer = client.post("/api/auth/demo")
    assert (answer.status_code, answer.json()["error"]["code"]) == (404, "not_found")
    assert not answer.cookies


def test_the_demo_sign_in_waits_for_the_first_reset(
    demo_mode: None, client: TestClient, run_jobs: RunJobs
) -> None:
    early = client.post("/api/auth/demo")
    assert (early.status_code, early.json()["error"]["code"]) == (503, "demo_not_ready")
    clean_up()
    run_jobs()
    signed_in = client.post("/api/auth/demo")
    assert (signed_in.status_code, signed_in.json()["id"]) == (200, str(demo.USER_ID))
    organisations = client.get("/api/organisations").json()["items"]
    assert [(item["id"], item["role"]) for item in organisations] == [
        (str(demo.ORGANISATION_ID), "treasurer")
    ]


def test_the_demo_sign_in_is_limited_for_each_address(
    visitor: Caller, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "Clock":
            return cls.fromtimestamp(now.timestamp(), tz)

    monkeypatch.setattr(rate_limit, "datetime", Clock)
    statuses = [client.post("/api/auth/demo").status_code for _ in range(31)]
    assert statuses == [200] * 30 + [429]


# Statements


def upload(visitor: Caller, content: bytes) -> Any:
    return visitor.post(f"{BASE}/imports", files={"file": ("statement.csv", content, "text/csv")})


def statements(visitor: Caller) -> dict[str, bytes]:
    answer = visitor.get(f"{BASE}/demo-statements")
    assert answer.status_code == 200, answer.text
    items = answer.json()["items"]
    return {item["name"]: item["content"].encode() for item in items}


def test_only_the_exact_sample_statements_can_be_uploaded(visitor: Caller, db: Session) -> None:
    before = db.scalar(select(func.count()).select_from(StatementImport))
    files = statements(visitor)
    assert set(files) == {"english", "arabic"}
    for content in files.values():
        middle = len(content) // 2
        for changed in (
            bytes([content[0] ^ 1]) + content[1:],
            content[:middle] + bytes([content[middle] ^ 1]) + content[middle + 1 :],
            content[:-1] + bytes([content[-1] ^ 1]),
            content[:-1],
            content + b"\n",
            b"\xef\xbb\xbf" + content,
            content.replace(b"\n", b"\r\n"),
            content.replace(b"15.000", b"15.001").replace("١٥٫٠٠٠".encode(), "١٥٫٠٠١".encode()),
        ):
            assert changed != content
            refused = upload(visitor, changed)
            assert (refused.status_code, refused.json()["error"]["code"]) == (403, "demo_disabled")
    db.rollback()
    assert db.scalar(select(func.count()).select_from(StatementImport)) == before


def test_a_visitor_can_import_both_samples_and_the_repeated_row_is_not_counted_twice(
    visitor: Caller, run_jobs: RunJobs
) -> None:
    results = {}
    for name, content in statements(visitor).items():
        uploaded = upload(visitor, content)
        assert uploaded.status_code == 201, uploaded.text
        path = f"{BASE}/imports/{uploaded.json()['import']['id']}"
        mapping = {"mapping": uploaded.json()["suggested_mapping"]}
        saving = visitor.post(f"{path}/start", json={**mapping, "save_layout_as": "Lina Testwell"})
        assert saving.json()["error"]["code"] == "demo_disabled"
        started = visitor.post(f"{path}/start", json={**mapping, "save_layout_as": None})
        assert started.status_code == 200, started.text
        run_jobs()
        done = visitor.get(path).json()
        results[name] = (done["status"], done["imported_rows"], done["duplicate_rows"], done["bad_rows"])
    assert results == {"english": ("done", 4, 1, 0), "arabic": ("done", 4, 0, 0)}
    assert visitor.get(f"{BASE}/reports/reconciliation").json()["difference"] == "0.000"


def test_sample_statements_exist_only_in_the_demo(client: TestClient, make: Factory) -> None:
    organisation = make.organisation()
    owner = make.caller(client, make.member(organisation))
    assert owner.get(f"/organisations/{organisation.id}/demo-statements").status_code == 404


# The nightly reset


def resets(db: Session) -> list[Job]:
    db.rollback()
    return list(db.scalars(select(Job).where(Job.type == demo.RESET_JOB, Job.status == "queued")))


def test_the_reset_rebuilds_only_the_demo_organisation(
    visitor: Caller, db: Session, make: Factory, run_jobs: RunJobs
) -> None:
    other = make.request(make.collection(make.organisation()))
    old = set(db.scalars(select(Collection.id).where(Collection.organisation_id == demo.ORGANISATION_ID)))
    payer = db.scalars(
        select(PaymentRequest.id).where(PaymentRequest.organisation_id == demo.ORGANISATION_ID).limit(1)
    ).one()
    assert visitor.post(f"{BASE}/payment-requests/{payer}/cancel").status_code == 200
    run_jobs()

    [waiting] = resets(db)
    midnight = waiting.run_after.astimezone(AMMAN)
    assert (midnight.hour, midnight.minute) == (0, 0)
    assert timedelta(0) < waiting.run_after - datetime.now(UTC) <= timedelta(days=1)
    db.execute(update(Job).where(Job.id == waiting.id).values(run_after=datetime.now(UTC)))
    db.commit()
    run_jobs()

    db.expire_all()
    new = set(db.scalars(select(Collection.id).where(Collection.organisation_id == demo.ORGANISATION_ID)))
    assert len(new) == 1 and not new & old
    assert db.get(PaymentRequest, payer) is None
    assert db.get(PaymentRequest, other.id) is not None
    assert db.scalar(select(func.count()).select_from(Organisation)) == 2
    assert len(resets(db)) == 1
    assert visitor.get(f"{BASE}/dashboard").json()["totals"]["collected"] == "30.000"
    assert visitor.get(f"{BASE}/audit-events/verify").json()["intact"] is True
    assert db.scalar(select(func.count()).select_from(UserSession)) == 1


def test_the_clean_up_queues_one_reset_only(visitor: Caller, db: Session) -> None:
    clean_up()
    clean_up()
    assert len(resets(db)) == 1


def test_a_reset_job_does_nothing_without_demo_mode(
    visitor: Caller, db: Session, run_jobs: RunJobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = set(db.scalars(select(Collection.id)))
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    db.execute(update(Job).where(Job.status == "queued").values(run_after=datetime.now(UTC)))
    db.commit()
    run_jobs()
    db.expire_all()
    assert set(db.scalars(select(Collection.id))) == before
    clean_up()
    assert resets(db) == []
