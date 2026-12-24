"""The audit log: written with every change, holds no personal data, and shows when somebody edited it."""

import json
import re
import sys
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from app import audit_verify
from app.core.db import get_engine, get_sessionmaker
from app.core.security import hash_token
from app.main import app
from app.models import AuditEvent, Invitation, Membership, Organisation
from app.services import audit, invitations
from tests.factories import Factory
from tests.integration.access_routes import (
    CANARY,
    PAYER,
    TENANT_ROUTES,
    TenantRoute,
    World,
    snapshot,
)

CHANGING = [route for route in TENANT_ROUTES if route.changes]
RECORDED = [route for route in CHANGING if route.event]
changing = pytest.mark.parametrize("route", RECORDED, ids=lambda route: route.id)

_WRITE = re.compile(r"\s*(?:INSERT INTO|UPDATE|DELETE FROM) (\w+)")


@pytest.fixture(autouse=True)
def _no_emails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(invitations, "send_email", lambda *_: None)


@pytest.fixture
def client(db: Session) -> TestClient:
    return TestClient(app, base_url="https://testserver", raise_server_exceptions=False)


@pytest.fixture
def world(client: TestClient, make: Factory) -> World:
    return World(client, make)


@contextmanager
def committed_writes() -> Iterator[list[set[str]]]:
    """The tables written by each committed transaction."""
    open_writes: dict[int, set[str]] = {}
    committed: list[set[str]] = []

    def note(connection: Any, _cursor: Any, statement: str, *_: Any) -> None:
        if found := _WRITE.match(statement):
            open_writes.setdefault(id(connection), set()).add(found[1])

    def commit(connection: Any) -> None:
        if tables := open_writes.pop(id(connection), None):
            committed.append(tables)

    def rollback(connection: Any) -> None:
        open_writes.pop(id(connection), None)

    listeners: list[tuple[str, Callable[..., Any]]] = [
        ("before_cursor_execute", note),
        ("commit", commit),
        ("rollback", rollback),
    ]
    for name, listener in listeners:
        event.listen(get_engine(), name, listener)
    try:
        yield committed
    finally:
        for name, listener in listeners:
            event.remove(get_engine(), name, listener)


def events_of(session: Session, organisation_id: uuid.UUID) -> list[AuditEvent]:
    session.rollback()
    query = select(AuditEvent).where(AuditEvent.organisation_id == organisation_id)
    fresh = query.order_by(AuditEvent.position).execution_options(populate_existing=True)
    return list(session.scalars(fresh))


def assert_nothing_personal(events: list[AuditEvent]) -> None:
    for entry in events:
        content = json.dumps([entry.action, entry.target_type, entry.before, entry.after], ensure_ascii=False)
        assert CANARY.lower() not in content.lower()
        assert "@" not in content
        assert not re.search(r"\+?(962|0)?7[789][0-9]{7}", content)
        # Random tokens have 43 characters. Ids are shorter.
        assert not re.search(r"[A-Za-z0-9_-]{37,}", content), content


# Written with the change


def test_every_changing_route_says_what_it_records() -> None:
    for route in CHANGING:
        assert bool(route.event) != bool(route.no_event), route.id


@changing
def test_a_change_and_its_event_are_one_transaction(
    route: TenantRoute, client: TestClient, make: Factory, db: Session
) -> None:
    world = World(client, make, empty=route.empty)
    organisation_id, owner_id = world.organisation.id, world.users["owner"].id
    with committed_writes() as transactions:
        response = route.call(world.callers["owner"], world)
    assert response.status_code == route.status, response.text

    transactions = [tables for tables in transactions if tables != {"rate_limits"}]
    assert len(transactions) == 1, transactions
    assert "audit_events" in transactions[0]
    assert len(transactions[0]) > 1

    events = events_of(db, organisation_id)
    assert route.event in {entry.action for entry in events}
    assert {entry.actor_id for entry in events} == {owner_id}
    assert audit.verify_chain(db, organisation_id).intact
    assert_nothing_personal(events)


@pytest.mark.parametrize("route", [r for r in CHANGING if r.no_event], ids=lambda route: route.id)
def test_a_route_without_an_event_changes_nothing_that_needs_one(
    route: TenantRoute, world: World, db: Session
) -> None:
    with committed_writes() as transactions:
        assert route.call(world.callers["owner"], world).status_code == route.status
    written = set().union(*transactions) - {"rate_limits"}
    assert written <= {"statement_imports", "jobs", "webhook_deliveries"}


@pytest.fixture
def broken_audit_table(db: Session) -> Iterator[None]:
    db.execute(
        text(
            "CREATE FUNCTION refuse_event() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION 'no events today'; END $$"
        )
    )
    db.execute(
        text(
            "CREATE TRIGGER refuse BEFORE INSERT ON audit_events FOR EACH ROW EXECUTE FUNCTION refuse_event()"
        )
    )
    db.commit()
    yield
    db.rollback()
    db.execute(text("DROP FUNCTION refuse_event CASCADE"))
    db.commit()


@changing
def test_a_change_that_cannot_be_recorded_does_not_happen(
    route: TenantRoute, client: TestClient, make: Factory, db: Session, broken_audit_table: None
) -> None:
    world = World(client, make, empty=route.empty)
    before = snapshot(db)
    assert route.call(world.callers["owner"], world).status_code == 500
    assert snapshot(db) == before


def test_exporting_personal_data_is_recorded(world: World, db: Session) -> None:
    route = next(r for r in TENANT_ROUTES if r.path.endswith("/personal-data"))
    assert route.call(world.callers["owner"], world).status_code == 200
    events = events_of(db, world.organisation.id)
    assert [entry.action for entry in events] == ["collection.personal_data_exported"]
    assert_nothing_personal(events)


def test_changes_outside_the_organisations_address_are_recorded(
    world: World, client: TestClient, make: Factory, db: Session
) -> None:
    claim = client.post(f"/api/public/payments/{world.page_token}/claim")
    assert claim.status_code == 200
    assert client.post(f"/api/public/payments/{world.page_token}/claim").status_code == 200
    created = client.post(
        f"/api/v1/collections/{world.text('collection_id')}/payment-requests",
        json=PAYER,
        headers={"Authorization": f"Bearer {world.secret}", "Idempotency-Key": f"{CANARY}-1"},
    )
    assert created.status_code == 201
    guest = make.user()
    db.add(
        Invitation(
            organisation_id=world.organisation.id,
            email=guest.email,
            role="viewer",
            token_hash=hash_token("guest-token"),
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
    )
    db.commit()
    accepted = make.caller(client, guest).post("/invitations/accept", json={"token": "guest-token"})
    assert accepted.status_code == 200

    events = events_of(db, world.organisation.id)
    assert [(entry.action, entry.actor_id) for entry in events] == [
        ("payment_request.claimed", None),
        ("payment_request.created", None),
        ("member.joined", guest.id),
    ]
    assert_nothing_personal(events)

    new = make.caller(client, guest).post("/organisations", json={"name": f"{CANARY} club"})
    events = events_of(db, uuid.UUID(new.json()["id"]))
    assert [entry.action for entry in events] == ["organisation.created"]
    assert_nothing_personal(events)


def test_a_request_that_changes_nothing_records_nothing(world: World, db: Session) -> None:
    owner, base = world.callers["owner"], f"/organisations/{world.organisation.id}"
    calls = [
        ("PATCH", base, {"auto_confirm": True, "name": "Example club"}),
        ("PATCH", f"{base}/members/{world.text('user_id')}", {"role": "viewer"}),
        ("PATCH", f"{base}/webhooks/{world.text('webhook_id')}", {"enabled": True}),
        ("POST", f"{base}/collections/{world.text('collection_id')}/open", None),
        ("POST", f"{base}/review/{world.text('dismissed_id')}/dismiss", None),
    ]
    for method, path, body in calls:
        response = owner.request(method, path, json=body)
        assert response.is_success, response.text
    assert events_of(db, world.organisation.id) == []


# Tampering


@pytest.fixture
def organisation(make: Factory, db: Session) -> Organisation:
    """Has a log of five events."""
    organisation = make.organisation()
    for number in range(5):
        record(db, organisation.id, {"number": number})
        db.commit()
    return organisation


def record(session: Session, organisation_id: uuid.UUID, after: dict[Any, Any]) -> None:
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=None,
        action="test.event",
        target_type="test",
        target_id=uuid.uuid4(),
        after=after,
    )


@contextmanager
def unprotected(session: Session) -> Iterator[Session]:
    """What somebody with full access to the database can do."""
    session.rollback()
    session.execute(text("ALTER TABLE audit_events DISABLE TRIGGER audit_events_append_only"))
    yield session
    session.execute(text("ALTER TABLE audit_events ENABLE TRIGGER audit_events_append_only"))
    session.commit()


@pytest.mark.parametrize("statement", ["UPDATE audit_events SET action = 'x'", "DELETE FROM audit_events"])
def test_the_database_refuses_to_change_an_event(
    statement: str, organisation: Organisation, db: Session
) -> None:
    with pytest.raises(Exception, match="append-only"):
        db.execute(text(statement))
    db.rollback()
    assert len(events_of(db, organisation.id)) == 5


@pytest.mark.parametrize(
    "change",
    [
        "id = gen_random_uuid()",
        "actor_id = gen_random_uuid()",
        "action = 'test.other'",
        "target_type = 'other'",
        "target_id = NULL",
        "before = '{}'",
        """after = '{"number": 9}'""",
        "after = NULL",
        "request_id = 'x'",
        "created_at = created_at + interval '1 microsecond'",
        "previous_hash = repeat('0', 64)",
        "hash = repeat('0', 64)",
    ],
)
def test_a_changed_row_is_detected(
    change: str, organisation: Organisation, client: TestClient, make: Factory, db: Session
) -> None:
    position = events_of(db, organisation.id)[2].position
    with unprotected(db):
        db.execute(text(f"UPDATE audit_events SET {change} WHERE position = :p"), {"p": position})
    report = audit.verify_chain(db, organisation.id)
    assert (report.reason, report.broken_position, report.checked) == ("changed", position, 2)
    # The route says the same.
    owner = make.caller(client, make.member(organisation))
    answer = owner.get(f"/organisations/{organisation.id}/audit-events/verify").json()
    assert (answer["intact"], answer["reason"]) == (False, "changed")
    assert answer["broken_position"] == position


@pytest.mark.parametrize("index", [0, 2, 3])
def test_a_deleted_row_is_detected(index: int, organisation: Organisation, db: Session) -> None:
    events = events_of(db, organisation.id)
    after = events[index + 1].position
    with unprotected(db):
        db.execute(text("DELETE FROM audit_events WHERE position = :p"), {"p": events[index].position})
    report = audit.verify_chain(db, organisation.id)
    assert (report.reason, report.broken_position, report.checked) == ("missing", after, index)


def test_a_cut_off_end_shows_in_the_count_and_an_empty_log_is_broken(
    organisation: Organisation, db: Session
) -> None:
    before = audit.verify_chain(db, organisation.id)
    events = events_of(db, organisation.id)
    assert (before.checked, before.last_hash) == (5, events[-1].hash)
    last = events[-1].position
    with unprotected(db):
        db.execute(text("DELETE FROM audit_events WHERE position = :p"), {"p": last})
    cut = audit.verify_chain(db, organisation.id)
    assert (cut.intact, cut.checked) == (True, 4)
    assert cut.last_hash != before.last_hash
    with unprotected(db):
        db.execute(text("DELETE FROM audit_events"))
    assert audit.verify_chain(db, organisation.id).reason == "empty"


@pytest.mark.parametrize(("first", "second"), [(1, 2), (1, 3), (0, 4)])
def test_two_swapped_rows_are_detected(
    first: int, second: int, organisation: Organisation, db: Session
) -> None:
    events = events_of(db, organisation.id)
    a, b = events[first].position, events[second].position
    with unprotected(db):
        db.execute(text("CREATE TEMP TABLE swap ON COMMIT DROP AS SELECT * FROM audit_events"))
        db.execute(text("DELETE FROM audit_events WHERE position IN (:a, :b)"), {"a": a, "b": b})
        db.execute(text("UPDATE swap SET position = :a + :b - position"), {"a": a, "b": b})
        db.execute(
            text(
                "INSERT INTO audit_events OVERRIDING SYSTEM VALUE "
                "SELECT * FROM swap WHERE position IN (:a, :b)"
            ),
            {"a": a, "b": b},
        )
    report = audit.verify_chain(db, organisation.id)
    assert (report.reason, report.broken_position, report.checked) == ("reordered", a, first)


def test_an_event_moved_to_another_organisation_is_detected_in_both(
    organisation: Organisation, make: Factory, db: Session
) -> None:
    other = make.organisation()
    record(db, other.id, {})
    db.commit()
    third = events_of(db, organisation.id)[2]
    with unprotected(db):
        db.execute(
            text("UPDATE audit_events SET organisation_id = :o WHERE position = :p"),
            {"o": other.id, "p": third.position},
        )
    assert audit.verify_chain(db, organisation.id).reason == "missing"
    assert audit.verify_chain(db, other.id).reason == "changed"


def test_the_command_checks_every_log_and_fails_on_a_broken_one(
    organisation: Organisation,
    make: Factory,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    deleted = uuid.uuid4()  # its organisation is gone, its log is not
    record(db, deleted, {})
    db.commit()
    monkeypatch.setattr(sys, "argv", ["audit_verify"])
    assert audit_verify.main() == 0
    assert capsys.readouterr().out.count(" ok\n") == 2

    with unprotected(db):
        db.execute(
            text("UPDATE audit_events SET action = 'x' WHERE organisation_id = :o"), {"o": organisation.id}
        )
    assert audit_verify.main() == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert [line for line in lines if "BROKEN reason=changed" in line and str(organisation.id) in line]

    monkeypatch.setattr(sys, "argv", ["audit_verify", "--organisation", str(deleted)])
    assert audit_verify.main() == 0


# The chain


def test_events_at_the_same_moment_make_one_chain(make: Factory, db: Session) -> None:
    organisations = [make.organisation().id, make.organisation().id]
    start = threading.Barrier(12)
    errors: list[BaseException] = []

    def work(number: int) -> None:
        try:
            start.wait(10)
            for turn in range(4):
                with get_sessionmaker()() as session:
                    # Two in one transaction, and every fourth transaction is given up.
                    record(session, organisations[number % 2], {"number": number, "turn": turn})
                    record(session, organisations[number % 2], {"number": number, "turn": turn})
                    if turn == 3:
                        session.rollback()
                    else:
                        session.commit()
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=work, args=(number,), daemon=True) for number in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert not errors
    assert not [thread for thread in threads if thread.is_alive()]
    for organisation_id in organisations:
        report = audit.verify_chain(db, organisation_id)
        assert (report.intact, report.checked) == (True, 6 * 3 * 2)


@pytest.mark.parametrize(
    "value",
    [
        {"name": "رسوم الورشة", "emoji": "✓", "escaped": 'quote " and \\ and \n'},
        {"nested": {"b": [1, None, True, {"z": "1.000", "a": "x"}], "a": {}}, "empty": []},
        {2: "integer key", 10: "sorts differently as text"},
        {"large": 10**30, "negative": -1},
        {"composed": "\u00e9", "decomposed": "e\u0301"},
    ],
)
def test_the_hash_survives_the_database(value: dict[Any, Any], make: Factory, db: Session) -> None:
    organisation = make.organisation()
    record(db, organisation.id, value)
    db.commit()
    db.expire_all()
    assert audit.verify_chain(db, organisation.id).intact


@pytest.mark.parametrize(
    "value", [1.5, 1e16, float("nan"), Decimal("1.000"), uuid.uuid4(), datetime.now(UTC)]
)
def test_values_that_would_break_the_hash_are_refused(value: Any, make: Factory, db: Session) -> None:
    organisation = make.organisation()
    with pytest.raises((ValueError, TypeError)):
        record(db, organisation.id, {"value": value})


# Reading


def _at(moment: datetime, organisation_id: uuid.UUID) -> AuditEvent:
    return AuditEvent(
        organisation_id=organisation_id,
        actor_id=None,
        action="test.event",
        target_type="test",
        created_at=moment,
        previous_hash="",
        hash="",
    )


def test_a_day_in_the_filter_is_a_day_in_amman(client: TestClient, make: Factory, db: Session) -> None:
    organisation = make.organisation()
    midnight = datetime(2026, 5, 31, 21, tzinfo=UTC)  # 1 June 2026, 00:00 in Amman
    moments = {
        "last of May": midnight - timedelta(microseconds=1),
        "first of June 1": midnight,
        "last of June 1": midnight + timedelta(days=1, microseconds=-1),
        "first of June 2": midnight + timedelta(days=1),
    }
    for moment in moments.values():
        db.add(_at(moment, organisation.id))
        db.commit()
    owner = make.caller(client, make.member(organisation))

    def found(**days: str) -> list[str]:
        params = {name.rstrip("_"): value for name, value in days.items()}
        answer = owner.get(f"/organisations/{organisation.id}/audit-events", params=params)
        assert answer.status_code == 200, answer.text
        times = [datetime.fromisoformat(item["created_at"]) for item in answer.json()["items"]]
        return [name for name, moment in moments.items() if moment in times]

    names = list(moments)
    assert found(from_="2026-06-01", to="2026-06-01") == names[1:3]
    assert found(from_="2026-06-02") == names[3:]
    assert found(to="2026-05-31") == names[:1]
    assert found(from_="2026-06-02", to="2026-06-01") == []
    assert found(from_=str(date.min), to=str(date.max)) == names


def test_pages_hold_every_event_once_and_former_members_lose_their_email(
    client: TestClient, make: Factory, db: Session
) -> None:
    organisation = make.organisation()
    owner = make.caller(client, make.member(organisation))
    former = make.member(organisation, "treasurer")
    for number in range(101):
        audit.record(
            db,
            organisation_id=organisation.id,
            actor_id=former.id if number % 2 else owner.user_id,
            action="test.event",
            target_type="test",
            target_id=None,
        )
    db.query(Membership).filter_by(user_id=former.id).delete()
    db.commit()
    url = f"/organisations/{organisation.id}/audit-events"
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    for expected in (50, 50, 1):
        page = owner.get(url, params={"cursor": cursor} if cursor else {}).json()
        assert len(page["items"]) == expected
        items += page["items"]
        cursor = page["next_cursor"]
    assert cursor is None
    positions = [item["position"] for item in items]
    assert positions == sorted(set(positions), reverse=True)
    emails = {item["actor"]["id"]: item["actor"]["email"] for item in items}
    assert emails[str(former.id)] is None
    assert emails[str(owner.user_id)]
