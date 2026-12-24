import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import Member, require
from app.core.db import SessionDep
from app.core.money import PositiveMoney
from app.core.permissions import Permission
from app.services import allocations, review

router = APIRouter(prefix="/organisations/{organisation_id}", tags=["review"])

Reviewer = Annotated[Member, Depends(require(Permission.REVIEW))]
# PostgreSQL cannot store the zero character.
Text = Annotated[str, Field(max_length=500, pattern=r"^[^\x00]*$")]


class Share(BaseModel):
    request_id: uuid.UUID
    amount: PositiveMoney


class ConfirmBody(BaseModel):
    allocations: Annotated[list[Share], Field(min_length=1, max_length=50)]


class Confirmed(BaseModel):
    allocation_ids: list[uuid.UUID]


class RejectBody(BaseModel):
    request_ids: Annotated[set[uuid.UUID], Field(min_length=1, max_length=50)]


class RefundBody(BaseModel):
    # Made by the form once, so sending it again records nothing new.
    id: uuid.UUID
    amount: PositiveMoney
    note: Text = ""


@router.get("/review")
def list_review(
    member: Reviewer, session: SessionDep, state: review.ReviewState = "suggested", cursor: str | None = None
) -> review.ReviewPage:
    return review.list_review(session, member.organisation_id, state, cursor)


@router.get("/review/counts")
def count_review(member: Reviewer, session: SessionDep) -> review.ReviewCounts:
    return review.count_review(session, member.organisation_id)


@router.get("/review/search")
def search_requests(
    member: Reviewer, session: SessionDep, q: Annotated[Text, Query()]
) -> review.SearchResult:
    return review.search_requests(session, member.organisation_id, q)


@router.post("/review/{transaction_id}/confirm")
def confirm(transaction_id: uuid.UUID, body: ConfirmBody, member: Reviewer, session: SessionDep) -> Confirmed:
    ids = allocations.confirm(
        session,
        member.organisation_id,
        member.user_id,
        transaction_id,
        [(share.request_id, share.amount) for share in body.allocations],
    )
    return Confirmed(allocation_ids=ids)


@router.post("/review/{transaction_id}/reject", status_code=204)
def reject(transaction_id: uuid.UUID, body: RejectBody, member: Reviewer, session: SessionDep) -> None:
    allocations.reject(session, member.organisation_id, member.user_id, transaction_id, body.request_ids)


@router.post("/review/{transaction_id}/dismiss", status_code=204)
def dismiss(transaction_id: uuid.UUID, member: Reviewer, session: SessionDep) -> None:
    allocations.dismiss(session, member.organisation_id, member.user_id, transaction_id)


@router.post("/review/{transaction_id}/restore", status_code=204)
def restore(transaction_id: uuid.UUID, member: Reviewer, session: SessionDep) -> None:
    allocations.restore(session, member.organisation_id, member.user_id, transaction_id)


@router.post("/allocations/{allocation_id}/reverse", status_code=204)
def reverse(allocation_id: uuid.UUID, member: Reviewer, session: SessionDep) -> None:
    allocations.reverse(session, member.organisation_id, member.user_id, allocation_id)


@router.post("/payment-requests/{request_id}/refunds", status_code=201)
def record_refund(
    request_id: uuid.UUID, body: RefundBody, member: Reviewer, session: SessionDep
) -> review.RefundItem:
    refund = allocations.record_refund(
        session, member.organisation_id, member.user_id, request_id, body.id, body.amount, body.note.strip()
    )
    return review.refund_item(refund, with_notes=True)


@router.get("/payment-requests/{request_id}/history")
def payment_history(
    request_id: uuid.UUID, member: Annotated[Member, Depends(require(Permission.VIEW))], session: SessionDep
) -> review.PaymentHistory:
    return review.payment_history(
        session, member.organisation_id, request_id, with_notes=member.can(Permission.VIEW_CONTACTS)
    )
