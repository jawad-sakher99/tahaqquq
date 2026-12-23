import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, StringConstraints

from app.api.deps import CurrentUser, Member, require
from app.core.db import SessionDep
from app.core.permissions import ROLE_PERMISSIONS, Permission
from app.models import Organisation
from app.models.accounts import Role
from app.services import organisations

router = APIRouter(prefix="/organisations", tags=["organisations"])

AnyMember = Annotated[Member, Depends(require(Permission.VIEW))]
ManageMembers = Annotated[Member, Depends(require(Permission.MANAGE_MEMBERS))]
ManageOrganisation = Annotated[Member, Depends(require(Permission.MANAGE_ORGANISATION))]

# One line, because the name is written in emails and PostgreSQL rejects a zero byte.
Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$"),
]


class OrganisationIn(BaseModel):
    name: Name


class OrganisationPatch(BaseModel):
    name: Name | None = None
    auto_confirm: bool | None = None


class OrganisationDelete(BaseModel):
    name: Name


class OrganisationOut(BaseModel):
    id: uuid.UUID
    name: str
    auto_confirm: bool
    role: Role
    permissions: list[Permission]


class OrganisationList(BaseModel):
    items: list[OrganisationOut]
    next_cursor: None = None


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    role: Role
    joined_at: datetime


class MemberList(BaseModel):
    items: list[MemberOut]
    next_cursor: None = None


class RoleIn(BaseModel):
    role: Role


def _out(organisation: Organisation, role: Role) -> OrganisationOut:
    return OrganisationOut(
        id=organisation.id,
        name=organisation.name,
        auto_confirm=organisation.auto_confirm,
        role=role,
        permissions=sorted(ROLE_PERMISSIONS[role]),
    )


@router.get("")
def list_organisations(user: CurrentUser, session: SessionDep) -> OrganisationList:
    rows = organisations.list_for_user(session, user.id)
    return OrganisationList(items=[_out(organisation, role) for organisation, role in rows])


@router.post("", status_code=201)
def create_organisation(body: OrganisationIn, user: CurrentUser, session: SessionDep) -> OrganisationOut:
    return _out(organisations.create(session, user, body.name), "owner")


@router.get("/{organisation_id}")
def get_organisation(member: AnyMember, session: SessionDep) -> OrganisationOut:
    return _out(organisations.get(session, member.organisation_id), member.role)


@router.patch("/{organisation_id}")
def update_organisation(
    body: OrganisationPatch, member: ManageOrganisation, session: SessionDep
) -> OrganisationOut:
    organisation = organisations.update(
        session, member.organisation_id, member.user_id, name=body.name, auto_confirm=body.auto_confirm
    )
    return _out(organisation, member.role)


@router.delete("/{organisation_id}", status_code=204)
def delete_organisation(body: OrganisationDelete, member: ManageOrganisation, session: SessionDep) -> None:
    organisations.delete_organisation(session, member.organisation_id, member.user_id, body.name)


@router.get("/{organisation_id}/members")
def list_members(member: AnyMember, session: SessionDep) -> MemberList:
    rows = organisations.list_members(session, member.organisation_id)
    return MemberList(
        items=[
            MemberOut(user_id=row.user_id, email=email, role=row.role, joined_at=row.created_at)
            for row, email in rows
        ]
    )


@router.patch("/{organisation_id}/members/{user_id}", status_code=204)
def change_role(user_id: uuid.UUID, body: RoleIn, member: ManageMembers, session: SessionDep) -> None:
    organisations.change_role(session, member.organisation_id, member.user_id, user_id, body.role)


@router.delete("/{organisation_id}/members/{user_id}", status_code=204)
def remove_member(user_id: uuid.UUID, member: ManageMembers, session: SessionDep) -> None:
    organisations.remove_member(session, member.organisation_id, member.user_id, user_id)


@router.post("/{organisation_id}/leave", status_code=204)
def leave_organisation(member: AnyMember, session: SessionDep) -> None:
    organisations.remove_member(session, member.organisation_id, member.user_id, member.user_id)
