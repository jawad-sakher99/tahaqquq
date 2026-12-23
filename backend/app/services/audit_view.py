"""Reads the audit log for the people who may see it."""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, time

from sqlalchemy import ColumnElement, DateTime, and_, cast, func, select
from sqlalchemy.orm import Session

from app.models import AuditEvent, Membership, User

PAGE_SIZE = 50


@dataclass(frozen=True)
class AuditFilters:
    action: str | None = None
    actor_id: uuid.UUID | None = None
    target_id: uuid.UUID | None = None
    from_date: date | None = None
    to_date: date | None = None  # included


def _amman(day: date, at: time) -> ColumnElement[datetime]:
    """A local moment in Amman as UTC. PostgreSQL converts it, because not every image has a time zone database."""
    return func.timezone(
        "Asia/Amman", cast(datetime.combine(day, at), DateTime()), type_=DateTime(timezone=True)
    )


def list_events(
    session: Session, organisation_id: uuid.UUID, filters: AuditFilters, cursor: int | None
) -> tuple[list[tuple[AuditEvent, str | None]], int | None]:
    """The newest events first, each with its actor's email, and the cursor of the next page.

    The email is None when the actor is no longer a member. It is looked up now and never stored in the log.
    """
    query = (
        select(AuditEvent, User.email)
        .outerjoin(
            Membership,
            and_(
                Membership.user_id == AuditEvent.actor_id,
                Membership.organisation_id == AuditEvent.organisation_id,
            ),
        )
        .outerjoin(User, User.id == Membership.user_id)
        .where(AuditEvent.organisation_id == organisation_id)
        .order_by(AuditEvent.position.desc())
        .limit(PAGE_SIZE + 1)
    )
    if cursor is not None:
        query = query.where(AuditEvent.position < cursor)
    if filters.action:
        query = query.where(AuditEvent.action == filters.action)
    if filters.actor_id:
        query = query.where(AuditEvent.actor_id == filters.actor_id)
    if filters.target_id:
        query = query.where(AuditEvent.target_id == filters.target_id)
    if filters.from_date:
        query = query.where(AuditEvent.created_at >= _amman(filters.from_date, time.min))
    if filters.to_date:
        query = query.where(AuditEvent.created_at <= _amman(filters.to_date, time.max))

    rows: list[tuple[AuditEvent, str | None]] = [(event, email) for event, email in session.execute(query)]
    page = rows[:PAGE_SIZE]
    return page, page[-1][0].position if len(rows) > PAGE_SIZE else None
