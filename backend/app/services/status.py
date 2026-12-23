"""Payment status is calculated from allocations and refunds. Nothing sets it by hand."""

from decimal import Decimal
from typing import Literal

from sqlalchemy import Subquery, func, select

from app.models import Allocation, PaymentRequest, RefundRecord

PaymentStatus = Literal["unpaid", "partial", "paid", "overpaid", "refunded", "cancelled"]

ZERO = Decimal("0.000")


def payment_status(*, due: Decimal, allocated: Decimal, refunded: Decimal, cancelled: bool) -> PaymentStatus:
    paid = allocated - refunded
    if cancelled:
        return "cancelled"
    if paid <= 0:
        return "refunded" if refunded > 0 else "unpaid"
    if paid < due:
        return "partial"
    return "paid" if paid == due else "overpaid"


def balances() -> Subquery:
    """One row per payment request: request_id, organisation_id, allocated, refunded, paid. Join it on request_id."""
    allocated = func.coalesce(
        select(func.sum(Allocation.amount))
        .where(Allocation.request_id == PaymentRequest.id, Allocation.reversed_at.is_(None))
        .correlate(PaymentRequest)
        .scalar_subquery(),
        ZERO,
    )
    refunded = func.coalesce(
        select(func.sum(RefundRecord.amount))
        .where(RefundRecord.request_id == PaymentRequest.id)
        .correlate(PaymentRequest)
        .scalar_subquery(),
        ZERO,
    )
    return select(
        PaymentRequest.id.label("request_id"),
        PaymentRequest.organisation_id,
        allocated.label("allocated"),
        refunded.label("refunded"),
        (allocated - refunded).label("paid"),
    ).subquery("balances")
