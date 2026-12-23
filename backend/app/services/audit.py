"""Append-only audit log. Every event's hash covers the event and the previous hash of its organisation."""

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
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
    session.flush()
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(str(organisation_id), 0))))
    previous = session.scalar(
        select(AuditEvent.hash)
        .where(AuditEvent.organisation_id == organisation_id)
        .order_by(AuditEvent.position.desc())
        .limit(1)
    )
    event = AuditEvent(
        id=uuid.uuid4(),
        organisation_id=organisation_id,
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        before=before,
        after=after,
        request_id=request_id_var.get(),
        created_at=datetime.now(UTC),
        previous_hash=previous or GENESIS_HASH,
    )
    event.hash = event_hash(event)
    session.add(event)
    session.flush()
    # Whatever is worth an audit event is worth a refresh of the open screens.
    publish_change(session, organisation_id)
