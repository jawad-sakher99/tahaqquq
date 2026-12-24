"""Members, roles and invitations, also when two people act at the same moment."""

import re
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any, Self

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker
from app.core.security import hash_token
from app.main import app
from app.models import AuditEvent, Base, Invitation, Job, Membership, Organisation, User
from app.services import audit, imports, invitations, rate_limit, webhooks
from tests.factories import Caller, Factory
from tests.integration.access_routes import MAPPING, TENANT_ROUTES, TenantRoute, World, snapshot


@pytest.fixture
def client(db: Session) -> TestClient:
    return TestClient(app, base_url="https://testserver", raise_server_exceptions=False)


@pytest.fixture
def world(client: TestClient, make: Factory) -> World:
    return World(client, make)


@pytest.fixture(autouse=True)
def outbox(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(invitations, "send_email", lambda *message: sent.append(message))
    return sent


def code(response: Response) -> tuple[int, str | None]:
    return response.status_code, response.json().get("error", {}).get("code")


def together(*calls: Callable[[], Response]) -> list[Response]:
    start = threading.Barrier(len(calls))

    def run(call: Callable[[], Response]) -> Response:
        start.wait(5)
        return call()

    pool = ThreadPoolExecutor(len(calls))
    try:
        return [future.result(15) for future in [pool.submit(run, call) for call in calls]]
    finally:
        pool.shutdown(wait=False)


def somebody_waits_for_a_lock(db: Session) -> bool:
    waiting = db.scalar(
        text(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
        )
    )
    db.rollback()
    return bool(waiting)


def wait_until(condition: Callable[[], bool], seconds: float = 8) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


# Owners


def test_the_last_owner_stays(client: TestClient, make: Factory, db: Session) -> None:
    organisation = make.organisation()
    owner = make.caller(client, make.member(organisation))
    make.member(organisation, "treasurer")
    base = f"/organisations/{organisation.id}"
    before = snapshot(db)
    assert code(owner.post(f"{base}/leave")) == (409, "last_owner")
    own = f"{base}/members/{owner.user_id}"
    assert code(owner.request("DELETE", own)) == (409, "last_owner")
    for role in ("treasurer", "viewer"):
        assert code(owner.request("PATCH", own, json={"role": role})) == (409, "last_owner")
    assert snapshot(db) == before
    second = make.caller(client, make.member(organisation))
    assert owner.post(f"{base}/leave").status_code == 204
    assert code(owner.get(base)) == (404, "not_found")
    assert code(second.post(f"{base}/leave")) == (409, "last_owner")


@pytest.mark.parametrize("way", ["leave", "demote each other", "demote themselves", "remove each other"])
def test_two_owners_who_go_at_the_same_moment_leave_one_behind(
    way: str, client: TestClient, make: Factory, db: Session
) -> None:
    for _ in range(4):
        organisation = make.organisation()
        first, second = (make.caller(client, make.member(organisation)) for _ in range(2))
        base = f"/organisations/{organisation.id}"

        def go(caller: Caller, other: Caller, base: str = base) -> Callable[[], Response]:
            member = f"{base}/members/{caller.user_id if way == 'demote themselves' else other.user_id}"
            if way == "leave":
                return lambda: caller.post(f"{base}/leave")
            if way == "remove each other":
                return lambda: caller.request("DELETE", member)
            return lambda: caller.request("PATCH", member, json={"role": "viewer"})

        statuses = sorted(r.status_code for r in together(go(first, second), go(second, first)))
        assert statuses[0] == 204
        assert statuses[1] in (403, 404, 409)
        owners = select(Membership).where(
            Membership.organisation_id == organisation.id, Membership.role == "owner"
        )
        assert len(db.scalars(owners).all()) == 1
        db.rollback()


# A role that changes while a request is on its way


@pytest.mark.parametrize("removed", [False, True], ids=["demoted", "removed"])
@pytest.mark.parametrize(
    "route",
    [r for r in TENANT_ROUTES if r.path != "/leave" and (r.changes or r.path.endswith("/personal-data"))],
    ids=lambda route: route.id,
)
def test_a_change_that_waited_for_a_role_change_is_refused(
    route: TenantRoute, removed: bool, client: TestClient, make: Factory, db: Session
) -> None:
    """The request passed the check of the route with the old role, then waits while the role is taken away."""
    world = World(client, make, empty=route.empty)
    actor = world.users["owner"].id
    organisation_id = world.organisation.id
    with ThreadPoolExecutor(1) as pool, get_sessionmaker()() as other:
        other.execute(select(Organisation.id).where(Organisation.id == organisation_id).with_for_update())
        running: Future[Response] = pool.submit(route.call, world.callers["owner"], world)
        try:
            assert wait_until(lambda: running.done() or somebody_waits_for_a_lock(db))
            finished_before = running.done()
            membership = Membership.organisation_id == organisation_id, Membership.user_id == actor
            if removed:
                other.execute(delete(Membership).where(*membership))
            else:
                other.execute(update(Membership).where(*membership).values(role="viewer"))
        finally:
            other.commit()
        response = running.result(10)
    if finished_before:  # it needed no lock, so it came before the role change
        assert response.status_code == route.status
        assert route.event is None
        return
    assert code(response) == ((404, "not_found") if removed else (403, "forbidden"))
    assert db.scalars(select(AuditEvent)).all() == []


@pytest.mark.parametrize("path", ["/webhooks/{webhook_id}/test", "/webhook-deliveries/{delivery_id}/resend"])
def test_nothing_is_sent_by_hand_after_the_role_was_taken_away(
    path: str, world: World, monkeypatch: pytest.MonkeyPatch, db: Session
) -> None:
    """The role changes between the check of the route and the work."""
    limit = webhooks._limit_manual_sends

    def limit_then_demote(session: Session, organisation_id: uuid.UUID) -> None:
        limit(session, organisation_id)
        with get_sessionmaker().begin() as other:
            owner = Membership.user_id == world.users["owner"].id
            other.execute(update(Membership).where(owner).values(role="viewer"))

    monkeypatch.setattr(webhooks, "_limit_manual_sends", limit_then_demote)
    route = next(route for route in TENANT_ROUTES if route.path == path)
    assert code(route.call(world.callers["owner"], world)) == (403, "forbidden")
    assert db.scalars(select(Job)).all() == []


def test_a_role_change_waits_for_a_change_that_has_started(
    world: World, monkeypatch: pytest.MonkeyPatch, db: Session
) -> None:
    """Starting an import locks the organisation twice, the second time more strongly. That must not deadlock."""
    reached, go_on = threading.Event(), threading.Event()
    check = imports._check_same_file

    def paused(*args: Any) -> None:
        reached.set()
        assert go_on.wait(10)
        check(*args)

    monkeypatch.setattr(imports, "_check_same_file", paused)
    base = f"/organisations/{world.organisation.id}"
    treasurer, owner = world.callers["treasurer"], world.callers["owner"]
    start = f"{base}/imports/{world.text('import_id')}/start"
    with ThreadPoolExecutor(2) as pool:
        starting = pool.submit(lambda: treasurer.post(start, json={"mapping": MAPPING}))
        try:
            assert reached.wait(10)
            member = f"{base}/members/{treasurer.user_id}"
            demoting = pool.submit(lambda: owner.request("PATCH", member, json={"role": "viewer"}))
            assert wait_until(lambda: somebody_waits_for_a_lock(db))
            assert not demoting.done()
        finally:
            go_on.set()
        assert starting.result(10).status_code == 200
        assert demoting.result(10).status_code == 204
    actions = db.scalars(select(AuditEvent.action).order_by(AuditEvent.position)).all()
    assert actions == ["import.started", "member.role_changed"]
    assert code(treasurer.post(start, json={"mapping": MAPPING})) == (403, "forbidden")


def test_a_new_role_counts_from_the_next_request(world: World) -> None:
    base = f"/organisations/{world.organisation.id}"
    owner, viewer = world.callers["owner"], world.callers["viewer"]
    member = f"{base}/members/{viewer.user_id}"
    new = {"title": "New", "price_options": []}
    assert viewer.post(f"{base}/collections", json=new).status_code == 403
    assert owner.request("PATCH", member, json={"role": "treasurer"}).status_code == 204
    assert viewer.post(f"{base}/collections", json=new).status_code == 201
    assert owner.request("DELETE", member).status_code == 204
    assert code(viewer.post(f"{base}/collections", json=new)) == (404, "not_found")
    assert viewer.get("/organisations").json()["items"] == []


# Invitations


def invite(caller: Caller, world: World, email: str, role: str, outbox: list[Any]) -> str:
    """Returns the token from the email."""
    path = f"/organisations/{world.organisation.id}/invitations"
    response = caller.post(path, json={"email": email, "role": role})
    assert response.status_code == 201, response.text
    receiver, _, body = outbox[-1]
    assert receiver.lower() == email.lower()
    found = re.search(r"/invitation#(\S+)", body)
    assert found
    assert found[1] not in response.text
    return found[1]


def accept(caller: Caller, token: str) -> Response:
    return caller.post("/invitations/accept", json={"token": token})


INVALID = (404, "invitation_invalid")


@pytest.mark.parametrize("role", ["owner", "treasurer", "viewer"])
def test_an_invitation_gives_its_role_once(
    role: str, world: World, client: TestClient, make: Factory, outbox: list[Any], db: Session
) -> None:
    guest, stranger = make.user("guest@example.com"), make.caller(client, make.user())
    caller = make.caller(client, guest)
    token = invite(world.callers["owner"], world, "Guest@Example.com", role, outbox)
    # Somebody else with the link cannot use it, and does not use it up.
    assert code(accept(stranger, token)) == (403, "invitation_wrong_email")
    assert accept(caller, token).json() == {"organisation_id": str(world.organisation.id)}
    base = f"/organisations/{world.organisation.id}"
    assert caller.get(base).json()["role"] == role
    assert code(accept(caller, token)) == INVALID
    # Also not after the membership has ended.
    assert caller.post(f"{base}/leave").status_code == 204
    assert code(accept(caller, token)) == INVALID
    assert token not in str(db.scalars(select(Invitation.token_hash)).all())


def test_expired_revoked_and_unknown_invitations_are_the_same(
    world: World, client: TestClient, make: Factory, outbox: list[Any], db: Session
) -> None:
    owner, caller = world.callers["owner"], make.caller(client, make.user("guest@example.com"))
    base = f"/organisations/{world.organisation.id}/invitations"

    def pending(token: str) -> Any:
        db.rollback()
        return db.scalar(select(Invitation.id).where(Invitation.token_hash == hash_token(token)))

    old = invite(owner, world, "guest@example.com", "owner", outbox)
    new = invite(owner, world, "GUEST@example.com", "viewer", outbox)
    assert code(accept(caller, old)) == INVALID  # inviting again replaced it
    assert owner.request("DELETE", f"{base}/{pending(new)}").status_code == 204
    assert code(owner.request("DELETE", f"{base}/{pending(new)}")) == (404, "not_found")
    assert code(accept(caller, new)) == INVALID

    expired = invite(owner, world, "guest@example.com", "viewer", outbox)
    lives = db.scalar(select(Invitation.expires_at).where(Invitation.id == pending(expired)))
    assert lives is not None
    assert timedelta(days=6, hours=23) < lives - datetime.now(UTC) <= timedelta(days=7)
    db.execute(update(Invitation).values(expires_at=datetime.now(UTC)))
    db.commit()
    assert code(accept(caller, expired)) == INVALID
    assert code(accept(caller, "unknown")) == INVALID
    assert caller.get("/organisations").json()["items"] == []


@pytest.mark.parametrize("how", ["demoted", "removed", "left"])
def test_invitations_end_with_the_rights_of_their_sender(
    how: str, world: World, client: TestClient, make: Factory, outbox: list[Any]
) -> None:
    sender, second = world.callers["owner"], make.caller(client, world.second_owner)
    guests = [make.caller(client, make.user(f"guest{n}@example.com")) for n in range(2)]
    token = invite(sender, world, "guest0@example.com", "owner", outbox)
    kept = invite(second, world, "guest1@example.com", "viewer", outbox)
    base = f"/organisations/{world.organisation.id}"
    member = f"{base}/members/{sender.user_id}"
    response = {
        "demoted": lambda: second.request("PATCH", member, json={"role": "treasurer"}),
        "removed": lambda: second.request("DELETE", member),
        "left": lambda: sender.post(f"{base}/leave"),
    }[how]()
    assert response.status_code == 204
    assert code(accept(guests[0], token)) == INVALID
    assert accept(guests[1], kept).status_code == 200


def test_an_invitation_used_twice_at_once_makes_one_member(
    world: World, client: TestClient, make: Factory, outbox: list[Any], db: Session
) -> None:
    guest = make.user("guest@example.com")
    callers = [make.caller(client, guest) for _ in range(5)]
    token = invite(world.callers["owner"], world, guest.email, "viewer", outbox)
    responses = together(*[lambda caller=caller: accept(caller, token) for caller in callers])
    assert sorted(response.status_code for response in responses) == [200, 404, 404, 404, 404]
    assert len(db.scalars(select(Membership).where(Membership.user_id == guest.id)).all()) == 1
    assert len(db.scalars(select(AuditEvent).where(AuditEvent.action == "member.joined")).all()) == 1


def test_accepting_at_the_moment_of_revoking_is_one_or_the_other(
    world: World, client: TestClient, make: Factory, outbox: list[Any], db: Session
) -> None:
    owner = world.callers["owner"]
    base = f"/organisations/{world.organisation.id}/invitations"
    for number in range(5):
        guest = make.user(f"guest{number}@example.com")
        caller = make.caller(client, guest)
        token = invite(owner, world, guest.email, "treasurer", outbox)
        invitation = db.scalar(select(Invitation.id).where(Invitation.token_hash == hash_token(token)))
        db.rollback()
        joined, revoked = together(
            lambda caller=caller, token=token: accept(caller, token),  # type: ignore[misc]
            lambda path=f"{base}/{invitation}": owner.request("DELETE", path),  # type: ignore[misc]
        )
        assert sorted((joined.is_success, revoked.is_success)) == [False, True]
        member = db.scalar(select(Membership).where(Membership.user_id == guest.id))
        assert (member is not None) == joined.is_success
        db.rollback()


def test_unconfirmed_people_and_members_cannot_accept(
    world: World, client: TestClient, make: Factory, outbox: list[Any], db: Session
) -> None:
    guest = make.user("guest@example.com")
    token = invite(world.callers["owner"], world, guest.email, "viewer", outbox)
    db.execute(update(User).where(User.id == guest.id).values(email_verified_at=None))
    db.commit()
    caller = make.caller(client, guest)
    assert code(accept(caller, token)) == (403, "email_not_verified")
    assert code(caller.post("/organisations", json={"name": "New"})) == (403, "email_not_verified")
    path = f"/organisations/{world.organisation.id}/invitations"
    body = {"email": world.users["viewer"].email.upper(), "role": "owner"}
    assert code(world.callers["owner"].post(path, json=body)) == (409, "already_member")


def test_invitations_are_limited_and_a_failed_email_is_told(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_: str) -> None:
        raise OSError("mailbox guest@example.com refused")

    class Noon(datetime):  # a new day during the loop would start a new count
        @classmethod
        def now(cls, tz: Any = None) -> Self:
            return cls(2026, 6, 1, 12, tzinfo=tz)

    monkeypatch.setattr(rate_limit, "datetime", Noon)
    monkeypatch.setattr(invitations, "send_email", broken)
    owner, path = world.callers["owner"], f"/organisations/{world.organisation.id}/invitations"
    body = {"email": "guest@example.com", "role": "viewer"}
    assert [owner.post(path, json=body).status_code for _ in range(31)] == [502] * 30 + [429]
    assert "guest@example.com" not in caplog.text


# Settings


@pytest.mark.parametrize("name", ["", "   ", "two\nlines", "zero\x00byte", "x" * 101, None, 5])
def test_an_organisation_needs_a_one_line_name(name: Any, client: TestClient, make: Factory) -> None:
    response = make.caller(client, make.user()).post("/organisations", json={"name": name})
    assert code(response) == (422, "invalid_input")


# Deleting


def test_deleting_an_organisation_removes_everything_but_its_log(
    client: TestClient, make: Factory, db: Session, run_jobs: Callable[[], int]
) -> None:
    world, other = World(client, make), World(client, make)
    owner, base = world.callers["owner"], f"/organisations/{world.organisation.id}"
    organisation_id = world.organisation.id
    # Leaves a waiting import, a matching run and a webhook delivery behind.
    start = f"{base}/imports/{world.text('import_id')}/start"
    assert owner.post(start, json={"mapping": MAPPING}).status_code == 200
    assert owner.post(f"{base}/payment-requests/{world.text('request_id')}/cancel").status_code == 200

    before = snapshot(db)
    for wrong in ("example club", "Example", "x"):
        response = owner.request("DELETE", base, json={"name": wrong})
        assert code(response) == (422, "name_mismatch")
    assert snapshot(db) == before

    def rows(owner_id: uuid.UUID) -> dict[str, int]:
        tables = [table for table in Base.metadata.sorted_tables if "organisation_id" in table.columns]
        assert len(tables) > 12
        counts = {
            table.name: len(db.execute(select(table).where(table.c.organisation_id == owner_id)).all())
            for table in tables
        }
        db.rollback()
        return {name: count for name, count in counts.items() if count}

    of_other = rows(other.organisation.id)
    assert owner.request("DELETE", base, json={"name": "Example club"}).status_code == 204
    assert rows(organisation_id) == {"audit_events": 3}
    assert rows(other.organisation.id) == of_other
    assert audit.verify_chain(db, organisation_id).checked == 3
    db.rollback()

    assert code(owner.get(base)) == (404, "not_found")
    assert owner.get("/organisations").json()["items"] == []
    assert client.get(f"/api/public/payments/{world.page_token}").status_code == 404
    key = {"Authorization": f"Bearer {world.secret}"}
    payment = f"/api/v1/payment-requests/{world.text('request_id')}"
    assert client.get(payment, headers=key).status_code == 401

    db.execute(update(Job).values(run_after=datetime.now(UTC)))
    db.commit()
    assert run_jobs() >= 3
    db.expire_all()
    assert {(job.status, job.last_error) for job in db.scalars(select(Job))} == {("done", None)}
    assert rows(organisation_id) == {"audit_events": 3}
