"""Bank statements: upload, preview, start, cancel, and the jobs that import or clean up."""

import hashlib
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from time import perf_counter
from typing import Any, NoReturn

from sqlalchemy import func, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker
from app.core.errors import AppError, not_found
from app.core.metrics import observe_import
from app.core.permissions import Permission
from app.importing.files import HEADER_ROWS, MAX_ROWS, FileProblem, Row
from app.importing.mapping import (
    Mapping,
    date_format_of,
    header_signature,
    read_statement,
    suggest_mapping,
)
from app.importing.statement import (
    BadRow,
    StatementRow,
    StoredRow,
    check_row_count,
    edge_days,
    interpret,
    is_partial_day,
    may_repeat,
)
from app.importing.values import AMMAN
from app.jobs.queue import enqueue, handler
from app.models import LayoutProfile, Organisation, StatementImport, Transaction
from app.models.bank import ImportStatus
from app.services.allocations import request_matching
from app.services.audit import record
from app.services.organisations import hold_permission

PAGE_SIZE = 20
# Each unfinished import keeps its file in the database.
MAX_OPEN_UPLOADS = 5
KEEP_FILE = timedelta(hours=24)
_INSERT_ROWS = 1000


@dataclass(frozen=True)
class Upload:
    statement: StatementImport
    rows: list[Row]
    mapping: Mapping | None
    layout: LayoutProfile | None
    date_ambiguous: bool


@dataclass(frozen=True)
class Preview:
    valid: list[StatementRow]
    bad: list[BadRow]
    duplicate_rows: int
    warnings: list[str]


def list_imports(
    session: Session, organisation_id: uuid.UUID, cursor: uuid.UUID | None
) -> tuple[list[StatementImport], uuid.UUID | None]:
    """Newest first. The cursor is the last import of the previous page."""
    position = tuple_(StatementImport.created_at, StatementImport.id)
    query = select(StatementImport).where(StatementImport.organisation_id == organisation_id)
    if cursor:
        last = session.execute(
            select(StatementImport.created_at, StatementImport.id).where(
                StatementImport.id == cursor, StatementImport.organisation_id == organisation_id
            )
        ).one_or_none()
        if last is None:
            raise not_found()
        query = query.where(position < tuple_(*last))
    items = list(
        session.scalars(
            query.order_by(StatementImport.created_at.desc(), StatementImport.id.desc()).limit(PAGE_SIZE + 1)
        )
    )
    return items[:PAGE_SIZE], items[PAGE_SIZE - 1].id if len(items) > PAGE_SIZE else None


def get_import(
    session: Session, organisation_id: uuid.UUID, import_id: uuid.UUID, *, lock: bool = False
) -> StatementImport:
    query = select(StatementImport).where(
        StatementImport.id == import_id, StatementImport.organisation_id == organisation_id
    )
    statement = session.scalar(query.with_for_update() if lock else query)
    if statement is None:
        raise not_found()
    return statement


def upload(session: Session, organisation_id: uuid.UUID, user_id: uuid.UUID, content: bytes) -> Upload:
    layout_profile = None
    try:
        rows = read_statement(content)
        mapping, date_ambiguous = suggest_mapping(rows)
        layout = _find_layout(session, organisation_id, rows)
        if layout:
            layout_profile, mapping = layout
            date_ambiguous = False  # the user already chose the format for this layout
            detected = date_format_of(rows, mapping.header_row, mapping.date)
            if detected and detected != mapping.date_format:
                # The bank changed its dates. Without the layout, a person checks the columns again.
                layout_profile, mapping = None, mapping.model_copy(update={"date_format": detected})
        if mapping:
            check_row_count(rows, mapping.header_row)
    except FileProblem as problem:
        _refuse(problem)

    hold_permission(session, organisation_id, user_id, Permission.IMPORT_STATEMENTS)
    _cancel_old_uploads(session, organisation_id, user_id)
    statement = StatementImport(
        organisation_id=organisation_id,
        created_by=user_id,
        layout_profile_id=layout_profile.id if layout_profile else None,
        file_sha256=hashlib.sha256(content).hexdigest(),
        content=content,
        # Set here, so that reading them later needs no query. The database returns the other defaults.
        error=None,
        finished_at=None,
    )
    session.add(statement)
    session.flush()
    enqueue(session, "expire_import", _payload(statement), run_after=datetime.now(UTC) + KEEP_FILE)
    session.commit()
    return Upload(statement, rows, mapping, layout_profile, date_ambiguous)


def preview(session: Session, organisation_id: uuid.UUID, import_id: uuid.UUID, mapping: Mapping) -> Preview:
    statement = get_import(session, organisation_id, import_id)
    try:
        valid, bad = interpret(read_statement(_open_file(statement)), mapping)
    except FileProblem as problem:
        _refuse(problem)
    duplicates = session.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(
            Transaction.organisation_id == organisation_id,
            Transaction.fingerprint.in_([row.fingerprint for row in valid]),
        )
    )
    stored = _stored_without_reference(session, organisation_id, edge_days(valid))
    partial = is_partial_day(valid, stored, datetime.now(AMMAN).date())
    warnings = ["partial_day"] if partial else []
    if may_repeat(valid, _stored_between(session, organisation_id, valid)):
        warnings.append("may_repeat")
    return Preview(valid, bad, duplicates or 0, warnings)


def start(
    session: Session,
    organisation_id: uuid.UUID,
    user_id: uuid.UUID,
    import_id: uuid.UUID,
    mapping: Mapping,
    save_layout_as: str | None,
) -> StatementImport:
    hold_permission(session, organisation_id, user_id, Permission.IMPORT_STATEMENTS)
    statement = get_import(session, organisation_id, import_id, lock=True)
    try:
        rows = read_statement(_open_file(statement))
        interpret(rows, mapping)
    except FileProblem as problem:
        _refuse(problem)
    chosen = mapping.model_dump(mode="json")
    _check_same_file(session, statement, chosen)
    if save_layout_as:
        values = {"name": save_layout_as, "mapping": chosen}
        statement.layout_profile_id = session.scalar(
            insert(LayoutProfile)
            .values(
                id=uuid.uuid4(),
                organisation_id=organisation_id,
                header_signature=header_signature(rows[mapping.header_row]),
                **values,
            )
            .on_conflict_do_update(
                index_elements=[LayoutProfile.organisation_id, LayoutProfile.header_signature], set_=values
            )
            .returning(LayoutProfile.id)
        )
    statement.mapping = chosen
    statement.status = "queued"
    enqueue(session, "run_import", _payload(statement))
    layout_id = str(statement.layout_profile_id) if save_layout_as else None
    _audit(session, statement, "import.started", user_id, {"mapping": chosen, "saved_layout_id": layout_id})
    session.commit()
    return statement


def cancel(
    session: Session, organisation_id: uuid.UUID, user_id: uuid.UUID, import_id: uuid.UUID
) -> StatementImport:
    """Waits for a running import, which holds the row, so an import is never cancelled halfway."""
    hold_permission(session, organisation_id, user_id, Permission.IMPORT_STATEMENTS)
    statement = get_import(session, organisation_id, import_id, lock=True)
    if statement.status == "cancelled":
        return statement
    if statement.status in ("done", "failed"):
        raise _not_open()
    _close(statement, "cancelled")
    _audit(session, statement, "import.cancelled", user_id)
    session.commit()
    return statement


@handler("run_import")
def run_import(session: Session, payload: dict[str, Any]) -> None:
    """All rows or none: they are saved together with the import's status and the job."""
    started = perf_counter()
    import_id, organisation_id = uuid.UUID(payload["import_id"]), uuid.UUID(payload["organisation_id"])
    # In its own transaction, because the job's one is invisible to the user until everything is done.
    with get_sessionmaker().begin() as progress:
        progress.execute(
            update(StatementImport)
            .where(
                StatementImport.id == import_id,
                StatementImport.organisation_id == organisation_id,
                StatementImport.status == "queued",
            )
            .values(status="running")
        )
    # Before the import, in the order of ADR 0002: deleting the organisation locks it first and then its rows.
    organisation = session.scalar(
        select(Organisation.id)
        .where(Organisation.id == organisation_id)
        .with_for_update(read=True, key_share=True)
    )
    if organisation is None:
        return
    statement = _lock_for_job(session, organisation_id, import_id)
    if statement is None or statement.status != "running":
        return  # cancelled, or this is the second run

    try:
        rows = read_statement(_stored_file(statement))
        valid, bad = interpret(rows, Mapping.model_validate(statement.mapping))
    except FileProblem as problem:
        statement.error = problem.code
        _close(statement, "failed")
    else:
        statement.total_rows = len(valid) + len(bad)
        statement.bad_rows = len(bad)
        statement.imported_rows = _insert(session, statement, valid)
        statement.duplicate_rows = len(valid) - statement.imported_rows
        _close(statement, "done")
        request_matching(session, organisation_id)
    _audit(session, statement, "import.finished", statement.created_by)
    if statement.error is None:
        observe_import(perf_counter() - started, statement.total_rows)


@handler("expire_import")
def expire_import(session: Session, payload: dict[str, Any]) -> None:
    """Runs a day after the upload and removes the file of an import that never finished."""
    import_id, organisation_id = uuid.UUID(payload["import_id"]), uuid.UUID(payload["organisation_id"])
    statement = _lock_for_job(session, organisation_id, import_id)
    if statement is None or statement.finished_at:
        return
    if statement.status == "uploaded":
        _close(statement, "cancelled")
        _audit(session, statement, "import.cancelled", None)
    else:
        statement.error = "import_expired"
        _close(statement, "failed")
        _audit(session, statement, "import.finished", None)


def _payload(statement: StatementImport) -> dict[str, Any]:
    return {"organisation_id": str(statement.organisation_id), "import_id": str(statement.id)}


def _refuse(problem: FileProblem) -> NoReturn:
    status = 413 if problem.code == "file_too_large" else 422
    raise AppError(status, problem.code, problem.message) from problem


def _not_open() -> AppError:
    return AppError(409, "import_not_open", "The import was already started, finished or cancelled.")


def _open_file(statement: StatementImport) -> bytes:
    if statement.status != "uploaded":
        raise _not_open()
    return _stored_file(statement)


def _stored_file(statement: StatementImport) -> bytes:
    if statement.content is None:
        raise RuntimeError("an unfinished import has no file")
    return statement.content


def _close(statement: StatementImport, status: ImportStatus) -> None:
    statement.status = status
    statement.content = None
    statement.finished_at = datetime.now(UTC)


def _audit(
    session: Session,
    statement: StatementImport,
    action: str,
    actor_id: uuid.UUID | None,
    extra: dict[str, Any] | None = None,
) -> None:
    after = {
        "status": statement.status,
        "total_rows": statement.total_rows,
        "imported_rows": statement.imported_rows,
        "duplicate_rows": statement.duplicate_rows,
        "bad_rows": statement.bad_rows,
        "error": statement.error,
        **(extra or {}),
    }
    record(
        session,
        organisation_id=statement.organisation_id,
        actor_id=actor_id,
        action=action,
        target_type="statement_import",
        target_id=statement.id,
        after=after,
    )


def _lock_for_job(
    session: Session, organisation_id: uuid.UUID, import_id: uuid.UUID
) -> StatementImport | None:
    return session.scalar(
        select(StatementImport)
        .where(StatementImport.id == import_id, StatementImport.organisation_id == organisation_id)
        .with_for_update()
    )


def _find_layout(
    session: Session, organisation_id: uuid.UUID, rows: list[Row]
) -> tuple[LayoutProfile, Mapping] | None:
    lines = {header_signature(row): index for index, row in reversed(list(enumerate(rows[:HEADER_ROWS])))}
    layouts = session.scalars(
        select(LayoutProfile).where(
            LayoutProfile.organisation_id == organisation_id, LayoutProfile.header_signature.in_(lines)
        )
    )
    # A file has one header row, so more than one match is unusual. The first row wins.
    for layout in sorted(layouts, key=lambda item: lines[item.header_signature]):
        mapping = Mapping.model_validate({**layout.mapping, "header_row": lines[layout.header_signature]})
        if mapping.fits(rows):
            return layout, mapping
    return None


def _cancel_old_uploads(session: Session, organisation_id: uuid.UUID, user_id: uuid.UUID) -> None:
    old = session.scalars(
        select(StatementImport)
        .where(StatementImport.organisation_id == organisation_id, StatementImport.status == "uploaded")
        .order_by(StatementImport.created_at.desc())
        .offset(MAX_OPEN_UPLOADS - 1)
        .with_for_update(skip_locked=True)
    ).all()
    for statement in old:
        _close(statement, "cancelled")
        _audit(session, statement, "import.cancelled", user_id)


def _check_same_file(session: Session, statement: StatementImport, mapping: dict[str, Any]) -> None:
    """The same file with other columns gives other fingerprints, so its money would be counted twice."""
    # Two starts at the same moment must see each other.
    session.execute(
        select(Organisation.id)
        .where(Organisation.id == statement.organisation_id)
        .with_for_update(key_share=True)
    )
    earlier = session.execute(
        select(StatementImport.mapping, StatementImport.status, StatementImport.imported_rows).where(
            StatementImport.organisation_id == statement.organisation_id,
            StatementImport.file_sha256 == statement.file_sha256,
            StatementImport.id != statement.id,
            StatementImport.status.in_(("queued", "running", "done")),
        )
    )
    for old_mapping, status, imported_rows in earlier:
        if old_mapping != mapping and (status != "done" or imported_rows):
            raise AppError(
                409, "already_imported", "This file was already imported with a different choice of columns."
            )


def _stored_without_reference(
    session: Session, organisation_id: uuid.UUID, days: Collection[date]
) -> set[str]:
    stored: set[str] = set()
    for day in days:
        begin = datetime.combine(day, time(), AMMAN)
        end = datetime.combine(day + timedelta(days=1), time(), AMMAN)
        stored.update(
            session.scalars(
                select(Transaction.fingerprint).where(
                    Transaction.organisation_id == organisation_id,
                    Transaction.bank_reference.is_(None),
                    Transaction.booked_at >= begin,
                    Transaction.booked_at < end,
                )
            )
        )
    return stored


def _stored_between(
    session: Session, organisation_id: uuid.UUID, rows: list[StatementRow]
) -> list[StoredRow]:
    if not rows:
        return []
    days = {row.day for row in rows}
    stored = session.execute(
        select(
            Transaction.booked_at,
            Transaction.amount,
            Transaction.direction,
            Transaction.sender_name,
            Transaction.note,
            Transaction.bank_reference,
            Transaction.fingerprint,
        )
        .where(
            Transaction.organisation_id == organisation_id,
            Transaction.booked_at >= datetime.combine(min(days), time(), AMMAN),
            Transaction.booked_at < datetime.combine(max(days) + timedelta(days=1), time(), AMMAN),
            # Only days of the file, or one wrong old date would load the organisation's whole history.
            func.date(func.timezone("Asia/Amman", Transaction.booked_at)).in_(days),
        )
        # shortcut: enough for a warning; busier days than two full files need the comparison in SQL.
        .limit(2 * MAX_ROWS)
    )
    return [StoredRow(*row) for row in stored]


def _insert(session: Session, statement: StatementImport, rows: list[StatementRow]) -> int:
    """Returns how many rows were new. Rows that an earlier import brought are left as they are."""
    # In one order everywhere, so two imports with the same rows wait for each other instead of deadlocking.
    rows = sorted(rows, key=lambda row: row.fingerprint)
    imported = 0
    for begin in range(0, len(rows), _INSERT_ROWS):
        values = [
            {
                "id": uuid.uuid4(),
                "organisation_id": statement.organisation_id,
                "import_id": statement.id,
                "booked_at": row.booked_at,
                "amount": row.amount,
                "direction": row.direction,
                "sender_name": row.sender_name,
                "note": row.note,
                "bank_reference": row.bank_reference,
                "fingerprint": row.fingerprint,
            }
            for row in rows[begin : begin + _INSERT_ROWS]
        ]
        # The rows are parameters and not part of the statement, which is then compiled only once.
        new = session.scalars(
            insert(Transaction)
            .on_conflict_do_nothing(index_elements=[Transaction.organisation_id, Transaction.fingerprint])
            .returning(Transaction.id),
            values,
        )
        imported += len(new.all())
    return imported
