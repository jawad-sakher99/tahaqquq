import uuid
from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from app.api.deps import Member, require
from app.core.db import SessionDep
from app.core.permissions import Permission
from app.services.audit import BrokenReason, verify_chain
from app.services.audit_view import AuditFilters, list_events

router = APIRouter(prefix="/organisations/{organisation_id}/audit-events", tags=["audit"])

AuditReader = Annotated[Member, Depends(require(Permission.VIEW_AUDIT))]


class Actor(BaseModel):
    id: uuid.UUID
    email: str | None  # None: no longer a member


class AuditEventOut(BaseModel):
    id: uuid.UUID
    position: int
    created_at: datetime
    action: str
    actor: Actor | None  # None: Tahaqquq did it by itself
    target_type: str
    target_id: uuid.UUID | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    request_id: str | None


class AuditPage(BaseModel):
    items: list[AuditEventOut]
    next_cursor: str | None


class ChainReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    intact: bool
    checked: int
    last_hash: str
    broken_position: int | None
    reason: BrokenReason | None


@router.get("")
def list_audit_events(
    member: AuditReader,
    session: SessionDep,
    action: Annotated[str | None, Query(max_length=100, pattern=r"^[a-z_.]*$")] = None,
    actor: uuid.UUID | None = None,
    target: uuid.UUID | None = None,
    from_date: Annotated[date | None, Query(alias="from")] = None,
    to_date: Annotated[date | None, Query(alias="to")] = None,
    cursor: Annotated[int | None, Query(ge=1, lt=2**63)] = None,
) -> AuditPage:
    filters = AuditFilters(action, actor, target, from_date, to_date)
    rows, next_cursor = list_events(session, member.organisation_id, filters, cursor)
    items = [
        AuditEventOut(
            id=event.id,
            position=event.position,
            created_at=event.created_at,
            action=event.action,
            actor=Actor(id=event.actor_id, email=email) if event.actor_id else None,
            target_type=event.target_type,
            target_id=event.target_id,
            before=event.before,
            after=event.after,
            request_id=event.request_id,
        )
        for event, email in rows
    ]
    return AuditPage(items=items, next_cursor=str(next_cursor) if next_cursor else None)


@router.get("/verify")
def verify_audit_events(member: AuditReader, session: SessionDep) -> ChainReportOut:
    return ChainReportOut.model_validate(verify_chain(session, member.organisation_id))
