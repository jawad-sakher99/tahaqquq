"""The last guard: triggers and constraints, attacked with SQL that skips the services."""

import uuid
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import get_engine
from app.models import PaymentRequest, Transaction
from tests.factories import Factory
from tests.integration.money_checks import World, together

INSERT = text(
    "INSERT INTO allocations (id, organisation_id, transaction_id, request_id, amount, source, reversed_at)"
    " VALUES (:id, :organisation, :transaction, :request, :amount, 'manual', :reversed_at)"
)


def allocate(
    session: Session,
    organisation_id: uuid.UUID,
    transfer: Transaction,
    request: PaymentRequest,
    amount: str,
    reversed_at: datetime | None = None,
) -> uuid.UUID:
    row_id = uuid.uuid4()
    values = {
        "id": row_id,
        "organisation": organisation_id,
        "transaction": transfer.id,
        "request": request.id,
        "amount": amount,
        "reversed_at": reversed_at,
    }
    session.execute(INSERT, values)
    return row_id


def refused(caught: pytest.ExceptionInfo[IntegrityError]) -> str | None:
    assert isinstance(caught.value.orig, psycopg.Error)
    return caught.value.orig.diag.constraint_name


def test_the_whole_amount_fits_and_a_thousandth_more_does_not(db: Session, make: Factory) -> None:
    world = World(make)
    transfer, request = world.transfer("10.000"), world.request()
    allocate(db, world.id, transfer, request, "9.999")
    allocate(db, world.id, transfer, world.request(), "0.001")
    db.commit()
    with pytest.raises(IntegrityError) as caught:
        allocate(db, world.id, transfer, request, "0.001")
    assert refused(caught) == "allocation_total"


def test_one_statement_with_two_rows_cannot_exceed_the_amount(db: Session, make: Factory) -> None:
    world = World(make)
    transfer, request = world.transfer("10.000"), world.request()
    with pytest.raises(IntegrityError) as caught:
        db.execute(
            text(
                "INSERT INTO allocations (id, organisation_id, transaction_id, request_id, amount, source)"
                " SELECT gen_random_uuid(), :o, :t, :r, 6, 'manual' FROM generate_series(1, 2)"
            ),
            {"o": world.id, "t": transfer.id, "r": request.id},
        )
    assert refused(caught) == "allocation_total"


def test_reversed_rows_do_not_count_until_someone_revives_them(db: Session, make: Factory) -> None:
    world = World(make)
    transfer, request = world.transfer("10.000"), world.request()
    old = allocate(db, world.id, transfer, request, "10.000", datetime.now(UTC))
    allocate(db, world.id, transfer, request, "10.000")
    db.commit()
    with pytest.raises(IntegrityError) as caught:
        db.execute(text("UPDATE allocations SET reversed_at = NULL WHERE id = :id"), {"id": old})
    assert refused(caught) == "allocation_total"


@pytest.mark.parametrize("column", ["amount", "transaction_id"])
def test_an_update_cannot_exceed_the_amount_either(db: Session, make: Factory, column: str) -> None:
    world = World(make)
    transfer, request = world.transfer("10.000"), world.request()
    row = allocate(db, world.id, transfer, request, "10.000")
    db.commit()
    value: Any = "10.001" if column == "amount" else world.transfer("9.999").id
    with pytest.raises(IntegrityError) as caught:
        db.execute(
            text(f"UPDATE allocations SET {column} = :value WHERE id = :id"), {"value": value, "id": row}
        )
    assert refused(caught) == "allocation_total"


def test_outgoing_money_is_never_allocated(db: Session, make: Factory) -> None:
    world = World(make)
    transfer = world.transfer("10.000", direction="out")
    with pytest.raises(IntegrityError) as caught:
        allocate(db, world.id, transfer, world.request(), "1.000")
    assert refused(caught) == "allocation_direction"


@pytest.mark.parametrize("foreign", ["transaction", "request", "label"])
def test_an_allocation_stays_inside_one_organisation(db: Session, make: Factory, foreign: str) -> None:
    mine, other = World(make), World(make)
    transfer = (other if foreign == "transaction" else mine).transfer("10.000")
    request = (other if foreign == "request" else mine).request()
    with pytest.raises(IntegrityError) as caught:
        allocate(db, (other if foreign == "label" else mine).id, transfer, request, "1.000")
    assert refused(caught) == "allocation_organisation"


@pytest.mark.parametrize("amount", ["0", "-1"])
def test_an_allocation_is_more_than_nothing(db: Session, make: Factory, amount: str) -> None:
    world = World(make)
    with pytest.raises(IntegrityError):
        allocate(db, world.id, world.transfer(), world.request(), amount)


def test_raw_inserts_at_the_same_moment_never_exceed_the_amount(db: Session, make: Factory) -> None:
    """Nothing locks the transfer first here, so a deadlock error is acceptable. Too much money is not."""
    world = World(make)
    transfer = world.transfer("10.000")
    requests = [world.request() for _ in range(12)]
    outcomes = together(
        [lambda s, request=request: allocate(s, world.id, transfer, request, "4.000") for request in requests]
    )
    total = db.scalar(text("SELECT sum(amount) FROM allocations"))
    assert total == 4 * [o.name for o in outcomes].count("ok")
    assert total in (4, 8)
    assert {o.name for o in outcomes} <= {"ok", "IntegrityError 23514", "OperationalError 40P01"}


@pytest.mark.parametrize("level", ["REPEATABLE READ", "SERIALIZABLE"])
def test_an_isolation_level_that_hides_other_allocations_is_refused(
    db: Session, make: Factory, level: str
) -> None:
    world = World(make)
    transfer, request = world.transfer("10.000"), world.request()
    engine = get_engine().execution_options(isolation_level=level)
    with Session(engine) as old, pytest.raises(IntegrityError) as caught:
        old.execute(text("SELECT count(*) FROM allocations"))  # the snapshot begins
        allocate(db, world.id, transfer, request, "10.000")
        db.commit()
        allocate(old, world.id, transfer, request, "10.000")
    assert refused(caught) == "allocation_isolation"


def test_the_audit_log_cannot_be_truncated(db: Session) -> None:
    with pytest.raises(IntegrityError) as caught:
        db.execute(text("TRUNCATE audit_events"))
    assert refused(caught) == "audit_append_only"


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("amount", "14.000"),
        ("direction", "out"),
        ("booked_at", datetime(2026, 1, 1, tzinfo=UTC)),
        ("fingerprint", "other"),
        ("bank_reference", "OTHER"),
        ("bank_reference", None),
        ("id", uuid.uuid4()),
        ("sender_name", "Someone Else"),
        ("note", "TQ-000000"),
    ],
)
def test_what_the_bank_said_never_changes(db: Session, make: Factory, column: str, value: Any) -> None:
    transfer = World(make).transfer(note="Fee", sender_name="Example Payer", bank_reference="REF-1")
    with pytest.raises(IntegrityError) as caught:
        db.execute(
            text(f"UPDATE transactions SET {column} = :value WHERE id = :id"),
            {"value": value, "id": transfer.id},
        )
    assert refused(caught) == "transaction_immutable"


def test_a_transfer_cannot_move_to_another_import_or_organisation(db: Session, make: Factory) -> None:
    world, other = World(make), World(make)
    transfer = world.transfer()
    for column, value in (("import_id", other.statement.id), ("organisation_id", other.id)):
        with pytest.raises(IntegrityError) as caught:
            db.execute(
                text(f"UPDATE transactions SET {column} = :value WHERE id = :id"),
                {"value": value, "id": transfer.id},
            )
        assert refused(caught) == "transaction_immutable"
        db.rollback()


def test_the_texts_of_a_transfer_may_only_be_emptied(db: Session, make: Factory) -> None:
    transfer = World(make).transfer(note="Fee", sender_name="Example Payer")
    db.execute(
        text("UPDATE transactions SET note = '', sender_name = '' WHERE id = :id"), {"id": transfer.id}
    )
    db.commit()
    with pytest.raises(IntegrityError) as caught:
        db.execute(text("UPDATE transactions SET note = 'Fee' WHERE id = :id"), {"id": transfer.id})
    assert refused(caught) == "transaction_immutable"
