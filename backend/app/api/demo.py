"""Sample data for a new organisation."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import Member, require
from app.core.db import SessionDep
from app.core.permissions import Permission
from app.services.sample_data import create_sample_data

router = APIRouter(tags=["demo"])


class SampleDataOut(BaseModel):
    collection_id: uuid.UUID


@router.post("/organisations/{organisation_id}/sample-data", status_code=201)
def add_sample_data(
    member: Annotated[Member, Depends(require(Permission.MANAGE_ORGANISATION))], session: SessionDep
) -> SampleDataOut:
    collection_id = create_sample_data(session, member.organisation_id, member.user_id)
    session.commit()
    return SampleDataOut(collection_id=collection_id)
