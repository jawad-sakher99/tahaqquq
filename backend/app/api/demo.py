"""Sample data for a new organisation, and what the web app needs to know about the live demo."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from starlette.requests import HTTPConnection

from app.api.deps import Member, require
from app.core.config import get_settings
from app.core.db import SessionDep
from app.core.logging import route_template
from app.core.permissions import Permission
from app.services import demo
from app.services.sample_data import create_sample_data

router = APIRouter(tags=["demo"])


def refuse_in_demo(connection: HTTPConnection) -> None:
    """Runs before every route. WebSockets have no method and only listen."""
    method = connection.scope.get("method", "GET")
    if not get_settings().demo_mode or method in ("GET", "HEAD", "OPTIONS"):
        return
    if (method, route_template(connection.scope)) not in demo.ALLOWED_WRITES:
        raise demo.demo_disabled()


class ConfigOut(BaseModel):
    demo_mode: bool


class SampleDataOut(BaseModel):
    collection_id: uuid.UUID


class SampleStatement(BaseModel):
    name: str
    content: str


class SampleStatements(BaseModel):
    items: list[SampleStatement]
    next_cursor: None = None


@router.get("/config")
def get_config() -> ConfigOut:
    return ConfigOut(demo_mode=get_settings().demo_mode)


@router.post("/organisations/{organisation_id}/sample-data", status_code=201)
def add_sample_data(
    member: Annotated[Member, Depends(require(Permission.MANAGE_ORGANISATION))], session: SessionDep
) -> SampleDataOut:
    collection_id = create_sample_data(session, member.organisation_id, member.user_id)
    session.commit()
    return SampleDataOut(collection_id=collection_id)


@router.get(
    "/organisations/{organisation_id}/demo-statements",
    dependencies=[Depends(require(Permission.IMPORT_STATEMENTS))],
)
def list_demo_statements(session: SessionDep) -> SampleStatements:
    statements = demo.sample_statements(session)
    return SampleStatements(
        items=[SampleStatement(name=name, content=content) for name, content in statements.items()]
    )
