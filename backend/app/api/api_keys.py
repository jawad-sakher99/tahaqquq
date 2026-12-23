import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.api.deps import Member, require
from app.core.db import SessionDep
from app.core.permissions import Permission
from app.services import api_keys
from app.services.api_keys import Scope

router = APIRouter(prefix="/organisations/{organisation_id}/api-keys", tags=["integrations"])

Integrator = Annotated[Member, Depends(require(Permission.MANAGE_INTEGRATIONS))]


class ApiKeyInput(BaseModel):
    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=80, pattern=r"^[^\x00-\x1f\x7f]+$"),
    ]
    scopes: list[Scope] = Field(min_length=1, max_length=2)


class ApiKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    prefix: str
    scopes: list[str]
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class NewApiKey(BaseModel):
    api_key: ApiKeyOut
    # The whole key. This is the only answer that holds it.
    secret: str


class ApiKeyList(BaseModel):
    items: list[ApiKeyOut]
    next_cursor: None = None


@router.get("")
def list_api_keys(member: Integrator, session: SessionDep) -> ApiKeyList:
    keys = api_keys.list_keys(session, member.organisation_id)
    return ApiKeyList(items=[ApiKeyOut.model_validate(key) for key in keys])


@router.post("", status_code=201)
def create_api_key(
    body: ApiKeyInput, member: Integrator, session: SessionDep, response: Response
) -> NewApiKey:
    key, secret = api_keys.create(
        session,
        organisation_id=member.organisation_id,
        actor_id=member.user_id,
        name=body.name,
        scopes=body.scopes,
    )
    response.headers["Cache-Control"] = "no-store"
    return NewApiKey(api_key=ApiKeyOut.model_validate(key), secret=secret)


@router.post("/{key_id}/revoke", status_code=204)
def revoke_api_key(key_id: uuid.UUID, member: Integrator, session: SessionDep) -> None:
    api_keys.revoke(session, organisation_id=member.organisation_id, actor_id=member.user_id, key_id=key_id)
