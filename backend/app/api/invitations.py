import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.api.deps import CurrentUser, Member, require
from app.core.db import SessionDep
from app.core.permissions import Permission
from app.models import Invitation
from app.models.accounts import Role
from app.services import invitations

router = APIRouter(tags=["invitations"])

ManageMembers = Annotated[Member, Depends(require(Permission.MANAGE_MEMBERS))]


class InvitationIn(BaseModel):
    email: EmailStr
    role: Role


class InvitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    role: Role
    expires_at: datetime


class InvitationList(BaseModel):
    items: list[InvitationOut]
    next_cursor: None = None


class AcceptIn(BaseModel):
    token: Annotated[str, Field(min_length=1, max_length=100)]


class AcceptOut(BaseModel):
    organisation_id: uuid.UUID


@router.get("/organisations/{organisation_id}/invitations")
def list_invitations(member: ManageMembers, session: SessionDep) -> InvitationList:
    pending = invitations.list_pending(session, member.organisation_id)
    return InvitationList(items=[InvitationOut.model_validate(item) for item in pending])


@router.post("/organisations/{organisation_id}/invitations", status_code=201, response_model=InvitationOut)
def create_invitation(body: InvitationIn, member: ManageMembers, session: SessionDep) -> Invitation:
    return invitations.create(session, member.organisation_id, member.user_id, body.email, body.role)


@router.delete("/organisations/{organisation_id}/invitations/{invitation_id}", status_code=204)
def revoke_invitation(invitation_id: uuid.UUID, member: ManageMembers, session: SessionDep) -> None:
    invitations.revoke(session, member.organisation_id, member.user_id, invitation_id)


@router.post("/invitations/accept")
def accept_invitation(body: AcceptIn, user: CurrentUser, session: SessionDep) -> AcceptOut:
    return AcceptOut(organisation_id=invitations.accept(session, user, body.token))
