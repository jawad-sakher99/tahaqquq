import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import Member, require
from app.core.db import SessionDep
from app.core.money import Money, format_money
from app.core.permissions import Permission
from app.models.collections import CollectionStatus
from app.services import collections, retention
from app.services.collections import CollectionInput, CollectionView

router = APIRouter(prefix="/organisations/{organisation_id}/collections", tags=["collections"])

Viewer = Annotated[Member, Depends(require(Permission.VIEW))]
Manager = Annotated[Member, Depends(require(Permission.MANAGE_COLLECTIONS))]
DataOwner = Annotated[Member, Depends(require(Permission.MANAGE_ORGANISATION))]


class PriceOptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    amount: Money


class TotalsOut(BaseModel):
    payers: int
    # Strings, because a sum can have more digits than one amount may have.
    expected: str
    collected: str


class CollectionOut(BaseModel):
    id: uuid.UUID
    title: str
    cliq_alias: str
    status: CollectionStatus
    opens_at: datetime | None
    closes_at: datetime | None
    created_at: datetime
    personal_data_deleted_at: datetime | None
    price_options: list[PriceOptionOut]
    totals: TotalsOut


class CollectionPage(BaseModel):
    items: list[CollectionOut]
    next_cursor: uuid.UUID | None


class DeletePersonalData(BaseModel):
    title: str = Field(max_length=200)


def _out(view: CollectionView) -> CollectionOut:
    collection = view.collection
    return CollectionOut(
        id=collection.id,
        title=collection.title,
        cliq_alias=collection.cliq_alias,
        status=collection.status,
        opens_at=collection.opens_at,
        closes_at=collection.closes_at,
        created_at=collection.created_at,
        personal_data_deleted_at=collection.personal_data_deleted_at,
        price_options=[PriceOptionOut.model_validate(option) for option in view.price_options],
        totals=TotalsOut(
            payers=view.totals.payers,
            expected=format_money(view.totals.expected),
            collected=format_money(view.totals.collected),
        ),
    )


@router.get("")
def list_collections(
    member: Viewer,
    session: SessionDep,
    status: CollectionStatus | None = None,
    cursor: uuid.UUID | None = None,
) -> CollectionPage:
    views, next_cursor = collections.list_collections(
        session, member.organisation_id, status=status, cursor=cursor
    )
    return CollectionPage(items=[_out(view) for view in views], next_cursor=next_cursor)


@router.post("", status_code=201)
def create_collection(member: Manager, session: SessionDep, data: CollectionInput) -> CollectionOut:
    return _out(collections.create_collection(session, member.organisation_id, member.user_id, data))


@router.get("/{collection_id}")
def get_collection(member: Viewer, session: SessionDep, collection_id: uuid.UUID) -> CollectionOut:
    return _out(collections.view_collection(session, member.organisation_id, collection_id))


@router.put("/{collection_id}")
def update_collection(
    member: Manager, session: SessionDep, collection_id: uuid.UUID, data: CollectionInput
) -> CollectionOut:
    """Replaces every field. A price option without an id is new, and one left out is removed."""
    return _out(
        collections.update_collection(session, member.organisation_id, member.user_id, collection_id, data)
    )


@router.post("/{collection_id}/open")
def open_collection(member: Manager, session: SessionDep, collection_id: uuid.UUID) -> CollectionOut:
    return _out(collections.open_collection(session, member.organisation_id, member.user_id, collection_id))


@router.post("/{collection_id}/close")
def close_collection(member: Manager, session: SessionDep, collection_id: uuid.UUID) -> CollectionOut:
    return _out(collections.close_collection(session, member.organisation_id, member.user_id, collection_id))


@router.get("/{collection_id}/personal-data", response_class=Response)
def export_personal_data(member: DataOwner, session: SessionDep, collection_id: uuid.UUID) -> Response:
    content = retention.export_personal_data(session, member.organisation_id, member.user_id, collection_id)
    return Response(
        content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="collection-{collection_id}.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/{collection_id}/delete-personal-data", status_code=204)
def delete_personal_data(
    member: DataOwner, session: SessionDep, collection_id: uuid.UUID, data: DeletePersonalData
) -> None:
    retention.delete_personal_data(session, member.organisation_id, member.user_id, collection_id, data.title)
