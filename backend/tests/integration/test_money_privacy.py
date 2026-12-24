"""Deleting a collection's personal data: the names go everywhere, the money and the audit log stay."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker
from app.jobs.cleanup import clean_up
from app.models import ApiKey, Base, Collection, PaymentRequest, Transaction, WebhookEndpoint
from app.services import allocations, collections, imports, integration, payment_requests, retention
from app.services.audit import verify_chain
from tests.factories import Factory
from tests.integration.money_checks import Action, World, assert_money_is_sound, overlap
from tests.integration.test_money_allocations import code_of, confirm, paid, refund, run, summary, undo

D = Decimal


def close(world: World, collection: Collection) -> Action:
    return lambda s: collections.close_collection(s, world.id, world.owner, collection.id)


def delete(world: World, collection: Collection) -> Action:
    return lambda s: retention.delete_personal_data(s, world.id, world.owner, collection.id, collection.title)


def exported(world: World) -> str:
    with get_sessionmaker()() as session:
        content = retention.export_personal_data(session, world.id, world.owner, world.collection.id)
    return content.decode("utf-8-sig")


def tables_with(db: Session, *words: str) -> set[str]:
    """Every table in which any column of any row still holds one of the words, also inside JSON and files."""
    db.rollback()
    found = set()
    for table in Base.metadata.sorted_tables:
        for row in db.execute(select(table)).mappings():
            content = " ".join(
                value.decode("utf-8", "replace") if isinstance(value, bytes) else repr(value)
                for value in row.values()
            )
            if any(word.casefold() in content.casefold() for word in words):
                found.add(table.name)
    return found


def money_rows(db: Session) -> dict[str, list[Any]]:
    db.rollback()
    queries = {
        "transactions": "SELECT id, amount, direction, booked_at, bank_reference, fingerprint FROM transactions",
        "requests": "SELECT id, amount_due, reference, claimed_at, cancelled_at FROM payment_requests",
        "allocations": "SELECT * FROM allocations",
        "refunds": "SELECT id, request_id, amount, created_by FROM refund_records",
        "audit": "SELECT * FROM audit_events WHERE action <> 'collection.personal_data_deleted'",
    }
    return {
        name: sorted(map(repr, db.execute(text(f"{query} ORDER BY 1")).all()))
        for name, query in queries.items()
    }


def test_nothing_personal_is_left_in_any_table(
    client: TestClient, make: Factory, db: Session, run_jobs: Callable[[], int]
) -> None:
    """Through the real services: payers from a file and from the API, an imported statement, a refund note."""
    world = World(make)
    db.add(
        WebhookEndpoint(
            organisation_id=world.id,
            url="https://receiver.example/hook",
            secret_encrypted="none",
            events=["payment.updated"],
        )
    )
    key = ApiKey(
        id=uuid.uuid4(),
        organisation_id=world.id,
        name="Example",
        prefix="tq_x",
        key_hash="none",
        scopes=["payment_requests:write"],
    )
    db.add(key)
    db.commit()
    payers = "name,phone,email,amount\nZaina Filemark,0791234567,zaina.filemark@example.com,15.000\n"
    created, _ = payment_requests.import_requests(
        db, collection=world.collection, content=payers.encode(), actor_id=world.owner
    )
    first = created[0][0]
    second = integration.create_payment_request(
        db,
        key,
        idempotency_key="one",
        collection_id=world.collection.id,
        payer_name="Omar Apimark",
        phone="+962797654321",
        email="omar.apimark@example.com",
        amount_due=D("20.000"),
        price_option_id=None,
    )
    statement = "\n".join(
        [
            "Date,Description,Sender,Amount,Reference",
            f"2026-12-01,Zaina Filemark {first['reference']},ZAINA FILEMARK,15.000,REF-1",
            f"2026-12-02,From Omar Apimark {second['reference']},OMAR APIMARK,19.000,REF-2",
        ]
    )
    upload = imports.upload(db, world.id, world.owner, statement.encode())
    assert upload.mapping
    imports.start(db, world.id, world.owner, upload.statement.id, upload.mapping, "Bank")
    # Only the jobs that are due now. The webhook has no working secret, so its delivery stays in the queue.
    db.execute(text("UPDATE jobs SET run_after = now() + interval '1 day' WHERE type = 'deliver_webhook'"))
    db.commit()
    run_jobs()
    transfer = db.scalars(select(Transaction).where(Transaction.bank_reference == "REF-2")).one()
    request = db.get_one(PaymentRequest, uuid.UUID(second["id"]))
    paid(world, transfer, request, "19.000")
    run(refund(world, request, "1.000"))
    db.execute(text("UPDATE refund_records SET note = 'Cash to Omar Apimark'"))
    db.commit()
    assert len(world.active()) == 2
    run(close(world, world.collection))

    words = ("filemark", "apimark", "791234567", "797654321")
    assert {"payment_requests", "transactions", "refund_records"} <= tables_with(db, *words)
    before = money_rows(db)
    run(delete(world, world.collection))
    assert tables_with(db, *words) == set()
    assert money_rows(db) == before
    assert_money_is_sound(world.id)
    assert client.get(f"/api/public/payments/{created[0][1]}").status_code == 404


@pytest.mark.parametrize("state", ["undone", "waiting for review"])
def test_names_go_from_transfers_that_are_not_confirmed_too(make: Factory, db: Session, state: str) -> None:
    """The bank note carries the payer's code, so the transfer belongs to this collection for everyone."""
    world = World(make)
    request = world.request(payer_name="Zaina Undonemark")
    transfer = world.paying(request, "14.000", sender_name="ZAINA UNDONEMARK")
    world.match()
    if state == "undone":
        run(undo(world, paid(world, transfer, request, "14.000")))
    run(close(world, world.collection))
    run(delete(world, world.collection))
    assert tables_with(db, "undonemark") == set()


def test_a_shared_transfer_keeps_its_texts_until_both_collections_are_deleted(
    make: Factory, db: Session
) -> None:
    world = World(make)
    other = make.collection(world.organisation, title="Trip")
    a, b = world.request("10.000"), world.request("10.000", collection=other)
    transfer = world.transfer("20.000", "From Zaina Sharedmark", sender_name="ZAINA SHAREDMARK")
    run(confirm(world, transfer, (a, "10.000"), (b, "10.000")))
    for collection in (world.collection, other):
        run(close(world, collection))
    run(delete(world, world.collection))
    assert tables_with(db, "sharedmark") == {"transactions"}
    run(delete(world, other))
    assert tables_with(db, "sharedmark") == set()
    assert_money_is_sound(world.id)


@pytest.mark.parametrize("confirm_first", [True, False])
def test_a_confirmation_at_the_same_moment_leaves_no_name_behind(
    make: Factory, db: Session, confirm_first: bool
) -> None:
    world = World(make)
    request = world.request()
    transfer = world.transfer(sender_name="ZAINA RACEMARK")
    run(close(world, world.collection))
    actions = [confirm(world, transfer, (request, "15.000")), delete(world, world.collection)]
    first, second = overlap(*(actions if confirm_first else reversed(actions)))
    assert first.name == "ok"
    assert " " not in second.name, second.name
    assert_money_is_sound(world.id)
    if world.active():
        assert tables_with(db, "racemark") == set()


@pytest.mark.parametrize("confirm_first", [True, False])
def test_a_confirmation_for_another_collection_at_the_same_moment_keeps_the_texts(
    make: Factory, db: Session, confirm_first: bool
) -> None:
    world = World(make)
    other = world.request(collection=make.collection(world.organisation, title="Trip"))
    transfer = world.transfer("30.000", sender_name="ZAINA OTHERMARK")
    paid(world, transfer, world.request(), "15.000")
    run(close(world, world.collection))
    actions = [confirm(world, transfer, (other, "15.000")), delete(world, world.collection)]
    first, second = overlap(*(actions if confirm_first else reversed(actions)))
    assert (first.name, second.name) == ("ok", "ok")
    if confirm_first:
        assert tables_with(db, "othermark") == {"transactions"}
    assert len(world.active()) == 2
    assert_money_is_sound(world.id)


def test_a_collection_with_deleted_data_takes_no_new_transfer(make: Factory, db: Session) -> None:
    world = World(make)
    request, other = world.request(), world.request(collection=make.collection(world.organisation))
    transfer = world.transfer("30.000", sender_name="ZAINA LATEMARK")
    run(close(world, world.collection))
    run(delete(world, world.collection))
    assert (
        code_of(confirm(world, transfer, (other, "15.000"), (request, "15.000"))) == "personal_data_deleted"
    )
    run(confirm(world, transfer, (other, "15.000")))
    assert_money_is_sound(world.id)


def test_a_transfer_suggested_for_another_collection_keeps_its_texts(make: Factory, db: Session) -> None:
    world = World(make)
    other = world.request(collection=make.collection(world.organisation, title="Trip"))
    request = world.request()
    transfer = world.transfer(
        "30.000", f"{request.reference} {other.reference}", sender_name="ZAINA BOTHMARK"
    )
    world.match()
    assert set(world.suggested(transfer)) == {request.id, other.id}
    run(close(world, world.collection))
    run(delete(world, world.collection))
    assert tables_with(db, "bothmark") == {"transactions"}


def test_a_rejected_transfer_belongs_to_someone_else_and_keeps_its_texts(make: Factory, db: Session) -> None:
    world = World(make)
    request = world.request()
    transfer = world.paying(request, "14.000", sender_name="ZAINA ELSEMARK")
    world.match()
    run(lambda s: allocations.reject(s, world.id, world.owner, transfer.id, {request.id}))
    run(close(world, world.collection))
    run(delete(world, world.collection))
    assert tables_with(db, "elsemark") == {"transactions"}


def test_the_export_holds_every_text_that_the_deletion_removes(make: Factory, db: Session) -> None:
    world = World(make)
    undone, waiting = world.request(), world.request()
    first = world.paying(undone, "14.000", sender_name="ZAINA UNDONEMARK")
    world.paying(waiting, "13.000", sender_name="OMAR WAITINGMARK")
    run(undo(world, paid(world, first, undone, "14.000")))
    world.match()
    content = exported(world)
    assert content.count("ZAINA UNDONEMARK") == content.count("OMAR WAITINGMARK") == 1


@pytest.mark.parametrize("end", ["rejected", "undone"])
def test_a_name_goes_when_the_last_collection_stops_needing_it(make: Factory, db: Session, end: str) -> None:
    world, neighbour = World(make), World(make)
    request, other = world.request(), world.request(collection=make.collection(world.organisation))
    transfer = world.transfer(
        "30.000", f"{request.reference} {other.reference}", sender_name="ZAINA SWEEPMARK"
    )
    neighbour.transfer(note="Fee", sender_name="OMAR ELSEMARK")
    world.transfer(note="Fee", sender_name="LINA UNRELATEDMARK")
    world.match()
    allocation = paid(world, transfer, other, "30.000") if end == "undone" else None
    run(close(world, world.collection))
    run(delete(world, world.collection))
    clean_up()
    assert tables_with(db, "sweepmark") == {"transactions"}, "the other collection still needs it"
    if allocation:
        run(undo(world, allocation))
        clean_up()
        assert tables_with(db, "sweepmark") == {"transactions"}, "it is suggested again"
    run(lambda s: allocations.reject(s, world.id, world.owner, transfer.id, {other.id}))
    clean_up()
    assert tables_with(db, "sweepmark") == set()
    assert tables_with(db, "elsemark") == tables_with(db, "unrelatedmark") == {"transactions"}
    assert_money_is_sound(world.id)


def test_the_clean_up_sees_a_confirmation_that_is_being_saved(make: Factory, db: Session) -> None:
    world = World(make)
    other = world.request(collection=make.collection(world.organisation))
    transfer = world.paying(world.request(), sender_name="ZAINA SAVEDMARK")
    world.match()
    # Linked to the deleted collection, but its names were not reached, as if someone else had needed it.
    run(close(world, world.collection))
    db.execute(
        update(Collection)
        .where(Collection.id == world.collection.id)
        .values(personal_data_deleted_at=datetime.now(UTC))
    )
    db.execute(text("UPDATE allocations SET reversed_at = now()"))
    db.commit()
    person, sweep = overlap(confirm(world, transfer, (other, "15.000")), retention.empty_unneeded_texts)
    assert (person.name, sweep.name) == ("ok", "ok")
    assert tables_with(db, "savedmark") == {"transactions"}


def test_a_rejection_counts_although_the_pair_was_suggested_before(make: Factory, db: Session) -> None:
    """Matching replaced its suggestion once, so the pair has a superseded row next to the rejected one."""
    world = World(make)
    request = world.request()
    transfer = world.paying(request, "14.000", sender_name="ZAINA TWICEMARK")
    world.match()
    run(
        lambda s: payment_requests.update_request(
            s,
            organisation_id=world.id,
            request_id=request.id,
            changes={"amount_due": D("16.000")},
            actor_id=world.owner,
        )
    )
    world.match()
    run(lambda s: allocations.reject(s, world.id, world.owner, transfer.id, {request.id}))
    statuses = db.scalars(text("SELECT status FROM match_suggestions ORDER BY status")).all()
    assert statuses == ["rejected", "superseded"]
    assert "TWICEMARK" not in exported(world)
    run(close(world, world.collection))
    run(delete(world, world.collection))
    assert tables_with(db, "twicemark") == {"transactions"}


def test_the_export_does_not_show_the_sender_of_money_that_belongs_to_someone_else(make: Factory) -> None:
    world = World(make)
    a, b = world.request(), world.request()
    transfer = world.transfer("15.000", f"{a.reference} {b.reference}", sender_name="ZAINA BMARK")
    world.match()
    assert set(world.suggested(transfer)) == {a.id, b.id}
    paid(world, transfer, b, "15.000")
    [line_a] = [line for line in exported(world).splitlines() if line.startswith(a.reference)]
    [line_b] = [line for line in exported(world).splitlines() if line.startswith(b.reference)]
    assert ("ZAINA BMARK" in line_a, "ZAINA BMARK" in line_b) == (False, True)


def test_money_that_was_undone_and_given_to_someone_else_is_not_the_first_payers_data(
    make: Factory, db: Session
) -> None:
    world = World(make)
    other = make.collection(world.organisation, title="Trip")
    wrong, right = world.request(), world.request(collection=other)
    transfer = world.transfer(sender_name="ZAINA RIGHTMARK")
    run(undo(world, paid(world, transfer, wrong, "15.000")))
    assert "RIGHTMARK" in exported(world), "nobody else has the money yet"
    paid(world, transfer, right, "15.000")
    assert "RIGHTMARK" not in exported(world)
    run(close(world, world.collection))
    run(delete(world, world.collection))
    clean_up()
    assert tables_with(db, "rightmark") == {"transactions"}
    run(close(world, other))
    run(delete(world, other))
    assert tables_with(db, "rightmark") == set()
    assert_money_is_sound(world.id)


def test_a_refund_after_the_deletion_brings_no_text_back(make: Factory, db: Session) -> None:
    world = World(make)
    request = world.request()
    paid(world, world.transfer(), request, "15.000")
    before = uuid.uuid4()
    run(refund(world, request, "1.000", before, "Cash to Omar Notemark"))
    run(close(world, world.collection))
    run(delete(world, world.collection))
    note = "Cash to Omar Notemark"
    assert code_of(refund(world, request, "2.000", note=note)) == "personal_data_deleted"
    run(refund(world, request, "2.000"))
    run(refund(world, request, "1.000", before, note))  # the form sends its first refund once more
    assert summary(world, request).paid == D("12.000")
    assert code_of(refund(world, request, "1.500", before)) == "refund_id_used"
    assert tables_with(db, "notemark") == set()
    assert_money_is_sound(world.id)


@pytest.mark.parametrize("refund_first", [True, False])
def test_a_refund_at_the_same_moment_leaves_no_text_behind(
    make: Factory, db: Session, refund_first: bool
) -> None:
    world = World(make)
    request = world.request()
    paid(world, world.transfer(), request, "15.000")
    run(close(world, world.collection))
    actions = [refund(world, request, "1.000", note="Omar Notemark"), delete(world, world.collection)]
    first, second = overlap(*(actions if refund_first else reversed(actions)))
    assert (first.name, second.name) == ("ok", "ok" if refund_first else "personal_data_deleted")
    assert tables_with(db, "notemark") == set()


def test_reports_and_undo_still_work_after_the_deletion(make: Factory, db: Session) -> None:
    world = World(make)
    request = world.request()
    allocation = paid(world, world.transfer(), request, "15.000")
    run(close(world, world.collection))
    run(delete(world, world.collection))
    assert summary(world, request).status == "paid"
    run(undo(world, allocation))
    world.match()
    assert summary(world, request).status == "unpaid"
    assert world.active() == []
    assert verify_chain(db, world.id).intact


def test_deleted_names_never_match_a_sender(make: Factory) -> None:
    world = World(make)
    request = world.request()
    run(close(world, world.collection))
    run(delete(world, world.collection))
    transfer = world.transfer(sender_name="—", booked_at=datetime.now(UTC))
    world.match()
    assert request.id not in world.suggested(transfer)
