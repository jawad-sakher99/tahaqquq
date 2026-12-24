"""What the review queue and a payment's history show. Reading only; changes are in allocations.py."""

import base64
import uuid
from collections import defaultdict
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import ColumnElement, and_, exists, func, or_, select, tuple_
from sqlalchemy.orm import InstrumentedAttribute, Session, aliased

from app.core.errors import AppError, not_found
from app.core.money import Money
from app.models import Allocation, MatchSuggestion, PaymentRequest, RefundRecord, Transaction
from app.models.matching import AllocationSource, Rule
from app.services.allocations import allocated_amount
from app.services.request_summary import RequestSummary, summaries, summarise, summary_query
from app.services.status import balances

PAGE_SIZE = 50
SEARCH_LIMIT = 20

ReviewState = Literal["suggested", "unmatched", "dismissed"]


class TransactionItem(BaseModel):
    id: uuid.UUID
    booked_at: datetime
    amount: Money
    remaining: Money
    sender_name: str
    note: str
    bank_reference: str | None
    dismissed_at: datetime | None
    # Another import brought a transfer that looks the same. It may be this one, read with other columns.
    may_repeat: bool


class SuggestionItem(BaseModel):
    id: uuid.UUID
    rule: Rule
    amount: Money
    score: int
    reasons: list[dict[str, Any]]
    request: RequestSummary


class ReviewItem(BaseModel):
    transaction: TransactionItem
    suggestions: list[SuggestionItem]


class ReviewPage(BaseModel):
    items: list[ReviewItem]
    next_cursor: str | None


class ReviewCounts(BaseModel):
    suggested: int
    unmatched: int
    dismissed: int


class SearchResult(BaseModel):
    items: list[RequestSummary]


class AllocationItem(BaseModel):
    id: uuid.UUID
    amount: Money
    source: AllocationSource
    transaction_id: uuid.UUID
    booked_at: datetime
    bank_reference: str | None
    created_at: datetime
    reversed_at: datetime | None


class RefundItem(BaseModel):
    id: uuid.UUID
    amount: Money
    # Free text can hold contact details, so it is null for members who may not see those.
    note: str | None
    created_at: datetime


class PaymentHistory(BaseModel):
    allocations: list[AllocationItem]
    refunds: list[RefundItem]


def _in_state(state: ReviewState) -> ColumnElement[bool]:
    if state == "dismissed":
        return Transaction.dismissed_at.is_not(None)
    suggested = exists().where(
        MatchSuggestion.transaction_id == Transaction.id, MatchSuggestion.status == "open"
    )
    return and_(
        Transaction.dismissed_at.is_(None),
        Transaction.amount > allocated_amount(),
        suggested if state == "suggested" else ~suggested,
    )


def list_review(
    session: Session, organisation_id: uuid.UUID, state: ReviewState, cursor: str | None
) -> ReviewPage:
    """Newest transfers first."""
    query = (
        select(Transaction, (Transaction.amount - allocated_amount()).label("remaining"))
        .where(
            Transaction.organisation_id == organisation_id, Transaction.direction == "in", _in_state(state)
        )
        .order_by(Transaction.booked_at.desc(), Transaction.id.desc())
        .limit(PAGE_SIZE + 1)
    )
    if cursor:
        query = query.where(tuple_(Transaction.booked_at, Transaction.id) < _decode_cursor(cursor))
    rows = session.execute(query).all()
    page = rows[:PAGE_SIZE]

    suggestions = session.scalars(
        select(MatchSuggestion)
        .where(
            MatchSuggestion.organisation_id == organisation_id,
            MatchSuggestion.transaction_id.in_([transaction.id for transaction, _ in page]),
            MatchSuggestion.status == "open",
        )
        .order_by(MatchSuggestion.score.desc(), MatchSuggestion.id)
    ).all()
    requests = summaries(session, organisation_id, {suggestion.request_id for suggestion in suggestions})
    by_transaction: defaultdict[uuid.UUID, list[SuggestionItem]] = defaultdict(list)
    for suggestion in suggestions:
        by_transaction[suggestion.transaction_id].append(
            SuggestionItem(
                id=suggestion.id,
                rule=suggestion.rule,
                amount=suggestion.amount,
                score=suggestion.score,
                reasons=suggestion.reasons,
                request=requests[suggestion.request_id],
            )
        )
    repeated = _may_repeat(session, organisation_id, [transaction.id for transaction, _ in page])
    items = [
        ReviewItem(
            transaction=TransactionItem(
                id=transaction.id,
                booked_at=transaction.booked_at,
                amount=transaction.amount,
                remaining=remaining,
                sender_name=transaction.sender_name,
                note=transaction.note,
                bank_reference=transaction.bank_reference,
                dismissed_at=transaction.dismissed_at,
                may_repeat=transaction.id in repeated,
            ),
            suggestions=by_transaction[transaction.id],
        )
        for transaction, remaining in page
    ]
    return ReviewPage(items=items, next_cursor=_encode_cursor(page[-1][0]) if len(rows) > PAGE_SIZE else None)


def _may_repeat(
    session: Session, organisation_id: uuid.UUID, transaction_ids: list[uuid.UUID]
) -> set[uuid.UUID]:
    """Those with a twin from another import: the same day in Amman and amount, and the same note or sender."""
    twin = aliased(Transaction)

    def day(booked_at: InstrumentedAttribute[datetime]) -> ColumnElement[date]:
        return func.date(func.timezone("Asia/Amman", booked_at))

    def same(ours: InstrumentedAttribute[str], theirs: InstrumentedAttribute[str]) -> ColumnElement[bool]:
        return and_(ours != "", func.lower(func.trim(ours)) == func.lower(func.trim(theirs)))

    return set(
        session.scalars(
            select(Transaction.id)
            .join(
                twin,
                and_(
                    twin.organisation_id == Transaction.organisation_id,
                    twin.amount == Transaction.amount,
                    day(twin.booked_at) == day(Transaction.booked_at),
                    twin.import_id != Transaction.import_id,
                ),
            )
            .where(
                Transaction.organisation_id == organisation_id,
                Transaction.id.in_(transaction_ids),
                twin.direction == "in",
                or_(same(Transaction.note, twin.note), same(Transaction.sender_name, twin.sender_name)),
            )
        )
    )


def _encode_cursor(transaction: Transaction) -> str:
    return base64.urlsafe_b64encode(f"{transaction.booked_at.isoformat()}|{transaction.id}".encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        booked_at, _, transaction_id = base64.urlsafe_b64decode(cursor).decode().partition("|")
        return datetime.fromisoformat(booked_at), uuid.UUID(transaction_id)
    except ValueError as exc:
        raise AppError(422, "invalid_cursor", "The page marker is not valid.") from exc


def count_review(session: Session, organisation_id: uuid.UUID) -> ReviewCounts:
    row = session.execute(
        select(
            func.count().filter(_in_state("suggested")).label("suggested"),
            func.count().filter(_in_state("unmatched")).label("unmatched"),
            func.count().filter(_in_state("dismissed")).label("dismissed"),
        )
        .select_from(Transaction)
        .where(Transaction.organisation_id == organisation_id, Transaction.direction == "in")
    ).one()
    return ReviewCounts(suggested=row.suggested, unmatched=row.unmatched, dismissed=row.dismissed)


def search_requests(session: Session, organisation_id: uuid.UUID, text: str) -> SearchResult:
    """By payer name or reference code. Cancelled and paid requests are found too: a person may still choose them."""
    text = text.strip()
    if not text:
        return SearchResult(items=[])
    code = text.replace("-", "").replace(" ", "")
    matches = PaymentRequest.payer_name.icontains(text, autoescape=True)
    if code:
        matches = or_(
            matches, func.replace(PaymentRequest.reference, "-", "").icontains(code, autoescape=True)
        )
    rows = session.execute(
        summary_query(balances())
        .where(PaymentRequest.organisation_id == organisation_id, matches)
        .order_by(PaymentRequest.payer_name, PaymentRequest.id)
        .limit(SEARCH_LIMIT)
    )
    return SearchResult(items=[summarise(*row) for row in rows])


def payment_history(
    session: Session, organisation_id: uuid.UUID, request_id: uuid.UUID, *, with_notes: bool
) -> PaymentHistory:
    found = session.scalar(
        select(PaymentRequest.id).where(
            PaymentRequest.organisation_id == organisation_id, PaymentRequest.id == request_id
        )
    )
    if found is None:
        raise not_found()
    allocations = session.execute(
        select(Allocation, Transaction.booked_at, Transaction.bank_reference)
        .join(Transaction, Transaction.id == Allocation.transaction_id)
        .where(Allocation.organisation_id == organisation_id, Allocation.request_id == request_id)
        .order_by(Allocation.created_at.desc(), Allocation.id)
    )
    refunds = session.scalars(
        select(RefundRecord)
        .where(RefundRecord.organisation_id == organisation_id, RefundRecord.request_id == request_id)
        .order_by(RefundRecord.created_at.desc(), RefundRecord.id)
    )
    return PaymentHistory(
        allocations=[
            AllocationItem(
                id=allocation.id,
                amount=allocation.amount,
                source=allocation.source,
                transaction_id=allocation.transaction_id,
                booked_at=booked_at,
                bank_reference=bank_reference,
                created_at=allocation.created_at,
                reversed_at=allocation.reversed_at,
            )
            for allocation, booked_at, bank_reference in allocations
        ],
        refunds=[refund_item(refund, with_notes=with_notes) for refund in refunds],
    )


def refund_item(refund: RefundRecord, *, with_notes: bool) -> RefundItem:
    return RefundItem(
        id=refund.id,
        amount=refund.amount,
        note=refund.note if with_notes else None,
        created_at=refund.created_at,
    )
