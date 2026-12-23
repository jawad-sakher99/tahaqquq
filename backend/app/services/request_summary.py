"""A payment request as every list shows it, with its calculated status. Contact details are never part of it."""

import uuid
from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import ColumnElement, Select, Subquery, and_, select
from sqlalchemy.orm import Session

from app.core.money import Money
from app.models import Collection, PaymentRequest
from app.services.status import ZERO, PaymentStatus, balances, payment_status

# "claimed" is the part of "unpaid" where the payer said they paid. A claim never changes the status.
StatusFilter = PaymentStatus | Literal["claimed"]


class RequestSummary(BaseModel):
    id: uuid.UUID
    reference: str
    payer_name: str
    collection_id: uuid.UUID
    collection_title: str
    amount_due: Money
    paid: Money
    # What is still owed: never below zero, and zero for a cancelled request.
    remaining: Money
    status: PaymentStatus
    claimed_at: datetime | None


def summary_query(balance: Subquery) -> Select[PaymentRequest, str, Decimal, Decimal]:
    """Rows for `summarise`. Pass `balances()`, and add the organisation filter yourself."""
    return (
        select(PaymentRequest, Collection.title, balance.c.allocated, balance.c.refunded)
        .join(Collection, Collection.id == PaymentRequest.collection_id)
        .join(balance, balance.c.request_id == PaymentRequest.id)
    )


def summarise(request: PaymentRequest, title: str, allocated: Decimal, refunded: Decimal) -> RequestSummary:
    cancelled = request.cancelled_at is not None
    paid = allocated - refunded
    return RequestSummary(
        id=request.id,
        reference=request.reference,
        payer_name=request.payer_name,
        collection_id=request.collection_id,
        collection_title=title,
        amount_due=request.amount_due,
        paid=paid,
        remaining=ZERO if cancelled else max(request.amount_due - paid, ZERO),
        status=payment_status(
            due=request.amount_due, allocated=allocated, refunded=refunded, cancelled=cancelled
        ),
        claimed_at=request.claimed_at,
    )


def summaries(
    session: Session, organisation_id: uuid.UUID, request_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, RequestSummary]:
    """Unknown ids and other organisations' ids are left out."""
    rows = session.execute(
        summary_query(balances()).where(
            PaymentRequest.organisation_id == organisation_id, PaymentRequest.id.in_(set(request_ids))
        )
    )
    return {
        request.id: summarise(request, title, allocated, refunded)
        for request, title, allocated, refunded in rows
    }


def has_status(balance: Subquery, status: StatusFilter) -> ColumnElement[bool]:
    """The same rules as `payment_status`, as a condition for the database."""
    paid, refunded, due = balance.c.paid, balance.c.refunded, PaymentRequest.amount_due
    if status == "cancelled":
        return PaymentRequest.cancelled_at.is_not(None)
    unpaid = and_(paid <= 0, refunded == 0)
    conditions: dict[StatusFilter, ColumnElement[bool]] = {
        "unpaid": unpaid,
        "claimed": and_(unpaid, PaymentRequest.claimed_at.is_not(None)),
        "refunded": and_(paid <= 0, refunded > 0),
        "partial": and_(paid > 0, paid < due),
        "paid": and_(paid > 0, paid == due),
        "overpaid": paid > due,
    }
    return and_(PaymentRequest.cancelled_at.is_(None), conditions[status])
