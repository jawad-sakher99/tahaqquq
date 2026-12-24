"""Append-only audit log. Every event's hash covers the event and the previous hash of its organisation."""

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, NoReturn

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.core.logging import request_id_var
from app.models import AuditEvent
from app.services.live import publish_change

GENESIS_HASH = "0" * 64


def event_hash(event: AuditEvent) -> str:
    content = {
        "id": str(event.id),
        "organisation_id": str(event.organisation_id),
        "actor_id": str(event.actor_id) if event.actor_id else None,
        "action": event.action,
        "target_type": event.target_type,
        "target_id": str(event.target_id) if event.target_id else None,
        "before": event.before,
        "after": event.after,
        "request_id": event.request_id,
        "created_at": event.created_at.astimezone(UTC).isoformat(),
        "previous_hash": event.previous_hash,
    }
    text = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _reject_float(value: str) -> NoReturn:
    raise ValueError("audit values never hold a float: write amounts as strings")


def _as_stored(value: dict[str, Any] | None) -> dict[str, Any] | None:
    """The value as JSONB gives it back, so the hash still fits after a round trip.

    Keys become strings here, before they are sorted for the hash. PostgreSQL rewrites floats such as 1e16.
    """
    if value is None:
        return None
    stored: dict[str, Any] = json.loads(json.dumps(value, allow_nan=False), parse_float=_reject_float)
    return stored


@dataclass(frozen=True)
class Entry:
    """What one event says. `before` and `after` as in `record`."""

    action: str
    target_type: str
    target_id: uuid.UUID | None
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None


def record(
    session: Session,
    *,
    organisation_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    action: str,
    target_type: str,
    target_id: uuid.UUID | None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    """Adds the event to the caller's transaction, so neither the change nor the event exists alone.

    `before` and `after` hold ids, amounts (as strings) and states, never names or contact details.
    Call it last: it holds the organisation's chain until the commit.
    """
    record_many(session, organisation_id, actor_id, [Entry(action, target_type, target_id, before, after)])


def record_many(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID | None, entries: Sequence[Entry]
) -> None:
    """The same as `record` for each entry in order, without asking the database for every link of the chain."""
    session.flush()
    # The lock and the read are separate statements: under READ COMMITTED the read then sees the event that the
    # previous holder of the lock committed.
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(str(organisation_id), 0))))
    previous = session.scalar(
        select(AuditEvent.hash)
        .where(AuditEvent.organisation_id == organisation_id)
        .order_by(AuditEvent.position.desc())
        .limit(1)
    )
    rows: list[dict[str, Any]] = []
    for entry in entries:
        row: dict[str, Any] = {
            "id": uuid.uuid4(),
            "organisation_id": organisation_id,
            "actor_id": actor_id,
            "action": entry.action,
            "target_type": entry.target_type,
            "target_id": entry.target_id,
            "before": _as_stored(entry.before),
            "after": _as_stored(entry.after),
            "request_id": request_id_var.get(),
            "created_at": datetime.now(UTC),
            "previous_hash": previous or GENESIS_HASH,
        }
        previous = row["hash"] = event_hash(AuditEvent(**row))
        rows.append(row)
    if not rows:
        return
    # One execution per row, in this order, so the positions follow the chain. render_nulls keeps it one batch.
    session.execute(insert(AuditEvent).execution_options(render_nulls=True), rows)
    # Whatever is worth an audit event is worth a refresh of the open screens.
    publish_change(session, organisation_id)


BrokenReason = Literal["empty", "changed", "missing", "reordered"]


@dataclass(frozen=True)
class ChainReport:
    """`checked` counts the intact events before the break, or all of them. `last_hash` belongs to the last one."""

    checked: int
    last_hash: str
    broken_position: int | None = None
    reason: BrokenReason | None = None

    @property
    def intact(self) -> bool:
        return self.reason is None


def verify_chain(session: Session, organisation_id: uuid.UUID) -> ChainReport:
    """Reads the log from the start and stops at the first event that does not fit.

    `changed`: the event no longer matches its own hash. `missing`: the event before it was removed or replaced.
    `reordered`: the event before it now stands somewhere else. `empty`: every organisation starts with
    organisation.created, so no events at all means they were removed.

    It cannot see events cut off the end, nor a chain recalculated from the change onwards: the hashes have no key.
    Keep `checked` and `last_hash` outside the database to notice both: `checked` never shrinks, and while it is the
    same, `last_hash` is too.
    """
    in_order = (
        select(AuditEvent)
        .where(AuditEvent.organisation_id == organisation_id)
        .order_by(AuditEvent.position)
        # populate_existing: compare what the database holds, not objects this session already has.
        .execution_options(yield_per=1000, populate_existing=True)
    )
    checked = 0
    previous = GENESIS_HASH
    broken: AuditEvent | None = None
    with session.scalars(in_order) as events:
        for event in events:
            if event_hash(event) != event.hash:
                return ChainReport(checked, previous, event.position, "changed")
            if event.previous_hash != previous:
                broken = event
                break
            checked += 1
            previous = event.hash
    if broken is None:
        return ChainReport(checked, previous) if checked else ChainReport(0, previous, reason="empty")
    moved = session.scalar(
        select(AuditEvent.id)
        .where(AuditEvent.organisation_id == organisation_id, AuditEvent.hash == broken.previous_hash)
        .limit(1)
    )
    return ChainReport(checked, previous, broken.position, "reordered" if moved else "missing")
