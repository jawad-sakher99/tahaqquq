"""Live updates: who may listen, what they learn, and when it ends."""

import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, text, update
from sqlalchemy.orm import Session
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from app.api import live
from app.core import security
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.security import ACCESS_COOKIE, create_access_token
from app.models import Membership, Organisation, User, UserSession
from app.services.live import hub, publish_change
from tests.factories import Factory

LIMIT_SECONDS = 10


class ImpatientEvent(threading.Event):
    """The listener rests two seconds after an error. A test does not wait for that."""

    def wait(self, timeout: float | None = None) -> bool:
        return super().wait(0.02 if timeout else timeout)


@pytest.fixture
def woken(monkeypatch: pytest.MonkeyPatch) -> list[uuid.UUID | None]:
    """What the listener heard. None means that it (re)connected."""
    heard: list[uuid.UUID | None] = []
    wake = hub._wake

    def note(organisation_id: uuid.UUID | None) -> None:
        wake(organisation_id)
        heard.append(organisation_id)

    monkeypatch.setattr(hub, "_wake", note)
    monkeypatch.setattr(hub, "_stop", ImpatientEvent())
    monkeypatch.setattr(live, "RECHECK_SECONDS", 0.2)
    return heard


@pytest.fixture
def listening(woken: list[uuid.UUID | None], client: TestClient) -> Iterator[TestClient]:
    wait_until(lambda: None in woken)
    yield client


def wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + LIMIT_SECONDS
    while not condition():
        assert time.monotonic() < deadline, "waited too long"
        time.sleep(0.02)


def start_session(db: Session, user: User) -> str:
    family = uuid.uuid4()
    db.add(
        UserSession(
            user_id=user.id,
            family_id=family,
            token_hash=uuid.uuid4().hex,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
    )
    db.commit()
    return create_access_token(user.id, family)


def connect(
    client: TestClient, organisation_id: uuid.UUID, token: str = "", origin: str | None = ""
) -> WebSocketTestSession:
    headers = {"cookie": f"{ACCESS_COOKIE}={token}"}
    if origin is not None:
        headers["origin"] = origin or get_settings().public_url
    session: WebSocketTestSession = client.websocket_connect(
        f"/api/organisations/{organisation_id}/live", headers=headers
    )
    return session


def receive(socket: WebSocketTestSession) -> dict[str, Any]:
    """The test client itself would wait for ever."""
    messages: list[Any] = []
    thread = threading.Thread(target=lambda: messages.append(socket.receive()), daemon=True)
    thread.start()
    thread.join(LIMIT_SECONDS)
    assert messages, "no message arrived"
    message: dict[str, Any] = messages[0]
    return message


def closing_code(socket: WebSocketTestSession) -> int:
    """Skips announcements until the server closes."""
    for _ in range(50):
        message = receive(socket)
        if message["type"] == "websocket.close":
            code: int = message["code"]
            return code
    raise AssertionError("the server does not close")


def announce(organisation: Organisation) -> None:
    with get_sessionmaker().begin() as session:
        publish_change(session, organisation.id)


def test_a_change_is_announced_without_any_data(listening: TestClient, db: Session, make: Factory) -> None:
    organisation = make.organisation()
    owner = make.caller(listening, make.member(organisation))
    token = start_session(db, make.member(organisation, "viewer"))
    with connect(listening, organisation.id, token) as socket:
        changed = owner.request("PATCH", f"/organisations/{organisation.id}", json={"name": "New name"})
        assert changed.status_code == 200
        assert receive(socket) == {"type": "websocket.send", "text": "changed"}


@pytest.mark.parametrize(
    "origin",
    [
        *(None, "null", "https://evil.example", "http://localhost", "http://localhost:25173.evil.example"),
        *("https://localhost:25173", "http://localhost:25173/x"),
    ],
)
def test_another_site_cannot_listen_with_the_users_cookies(
    origin: str | None, listening: TestClient, db: Session, make: Factory
) -> None:
    organisation = make.organisation()
    token = start_session(db, make.member(organisation))
    with (
        pytest.raises(WebSocketDisconnect) as refused,
        connect(listening, organisation.id, token, origin),
    ):
        pass
    assert refused.value.code == 4403


def test_only_signed_in_members_can_listen(
    listening: TestClient, db: Session, make: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    organisation = make.organisation()
    member = make.member(organisation)
    stranger = start_session(db, make.member(make.organisation()))
    revoked = start_session(db, member)
    db.execute(
        update(UserSession).where(UserSession.user_id == member.id).values(revoked_at=datetime.now(UTC))
    )
    db.commit()
    good = start_session(db, member)
    monkeypatch.setattr(security, "ACCESS_TOKEN_LIFETIME", timedelta(seconds=-1))
    expired = start_session(db, member)
    for organisation_id, token, code in (
        (organisation.id, "", 4401),
        (organisation.id, "nonsense", 4401),
        (organisation.id, revoked, 4401),
        (organisation.id, expired, 4401),
        (organisation.id, stranger, 4404),
        (uuid.uuid4(), good, 4404),
    ):
        with connect(listening, organisation_id, token) as socket:
            assert receive(socket)["code"] == code
    assert not hub._waiting


def test_a_removed_member_is_disconnected(listening: TestClient, db: Session, make: Factory) -> None:
    organisation = make.organisation()
    owner = make.caller(listening, make.member(organisation))
    member = make.member(organisation)
    with connect(listening, organisation.id, start_session(db, member)) as socket:
        removed = owner.request("DELETE", f"/organisations/{organisation.id}/members/{member.id}")
        assert removed.status_code == 204
        assert closing_code(socket) == 4404
    wait_until(lambda: not hub._waiting)


def test_constant_changes_do_not_keep_a_removed_member_connected(
    listening: TestClient, db: Session, make: Factory
) -> None:
    organisation = make.organisation()
    member = make.member(organisation)
    stop = threading.Event()

    def keep_busy() -> None:
        while not stop.wait(0.05):
            announce(organisation)

    with connect(listening, organisation.id, start_session(db, member)) as socket:
        busy = threading.Thread(target=keep_busy, daemon=True)
        busy.start()
        try:
            assert receive(socket)["text"] == "changed"
            db.execute(delete(Membership).where(Membership.user_id == member.id))
            db.commit()
            started = time.monotonic()
            assert closing_code(socket) == 4404
            assert time.monotonic() - started < 3
        finally:
            stop.set()
            busy.join(LIMIT_SECONDS)


def test_signing_out_ends_the_connection(listening: TestClient, db: Session, make: Factory) -> None:
    organisation = make.organisation()
    member = make.member(organisation)
    with connect(listening, organisation.id, start_session(db, member)) as socket:
        db.execute(update(UserSession).values(revoked_at=datetime.now(UTC)))
        db.commit()
        assert closing_code(socket) == 4401


def test_a_change_elsewhere_is_not_announced(
    listening: TestClient, db: Session, make: Factory, woken: list[uuid.UUID | None]
) -> None:
    mine, other = make.organisation(), make.organisation()
    member = make.member(mine)
    with (
        connect(listening, mine.id, start_session(db, member)) as socket,
        connect(listening, other.id, start_session(db, make.member(other))) as other_socket,
    ):
        announce(other)
        assert receive(other_socket)["text"] == "changed"
        assert other.id in woken
        db.execute(delete(Membership).where(Membership.user_id == member.id))
        db.commit()
        # The first message this socket ever gets is the end of the connection.
        assert receive(socket)["type"] == "websocket.close"


def test_only_a_committed_change_is_announced_and_only_once(
    listening: TestClient, db: Session, make: Factory, woken: list[uuid.UUID | None]
) -> None:
    undone, done = make.organisation(), make.organisation()
    woken.clear()
    publish_change(db, undone.id)
    db.rollback()
    for _ in range(3):
        publish_change(db, done.id)
    db.commit()
    wait_until(lambda: bool(woken))
    assert woken == [done.id]


def test_the_listener_recovers_and_asks_everyone_to_refresh(
    listening: TestClient, db: Session, make: Factory, woken: list[uuid.UUID | None]
) -> None:
    organisation = make.organisation()
    with connect(listening, organisation.id, start_session(db, make.member(organisation))) as socket:
        woken.clear()
        ended = db.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                " WHERE datname = current_database() AND query LIKE 'LISTEN %'"
            )
        ).all()
        db.commit()
        assert len(ended) == 1
        assert receive(socket)["text"] == "changed", "a change during the gap may have been missed"
        assert woken == [None]
        announce(organisation)
        assert receive(socket)["text"] == "changed"


def test_a_closed_browser_leaves_nothing_behind(listening: TestClient, db: Session, make: Factory) -> None:
    organisation = make.organisation()
    token = start_session(db, make.member(organisation))
    with connect(listening, organisation.id, token) as first, connect(listening, organisation.id, token):
        first.send_text("anything")
        wait_until(lambda: len(hub._waiting[organisation.id]) == 2)
    wait_until(lambda: not hub._waiting)
