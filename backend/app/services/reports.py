"""Totals for the dashboard and the two reports. PostgreSQL adds the money up; nothing here changes data."""

import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Any, get_args

from pydantic import BaseModel, ConfigDict, PlainSerializer
from sqlalchemy import (
    CTE,
    ColumnElement,
    ColumnExpressionArgument,
    DateTime,
    Label,
    Numeric,
    Subquery,
    Text,
    Uuid,
    case,
    cast,
    exists,
    func,
    literal,
    null,
    select,
    union_all,
)
from sqlalchemy.orm import Session

from app.core.errors import AppError, not_found
from app.core.money import format_money
from app.importing.values import AMMAN
from app.matching.reference import find_codes
from app.models import Allocation, Collection, MatchSuggestion, PaymentRequest, StatementImport, Transaction
from app.models.bank import ImportStatus
from app.models.collections import CollectionStatus
from app.services.request_summary import RequestSummary, has_status, summaries, summarise, summary_query
from app.services.status import ZERO, PaymentStatus, balances

OWING_ON_DASHBOARD = 8
RETURNED_ON_DASHBOARD = 5

# A sum can have more digits than `Money` allows for one amount.
Total = Annotated[Decimal, PlainSerializer(format_money, return_type=str, when_used="json")]


class Totals(BaseModel):
    """expected = collected + outstanding - overpaid. Cancelled requests are only in the last two fields."""

    model_config = ConfigDict(from_attributes=True)

    expected: Total
    collected: Total  # allocated minus refunded
    outstanding: Total
    overpaid: Total
    refunded: Total  # on every request, also the cancelled ones
    paid_on_cancelled: Total  # still held by the organiser for requests that were cancelled


class CollectionTotals(Totals):
    id: uuid.UUID
    title: str
    status: CollectionStatus


class ReviewWaiting(BaseModel):
    suggested: int
    unmatched: int


class LastImport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: ImportStatus
    imported_rows: int
    bad_rows: int
    created_at: datetime
    finished_at: datetime | None


class MaybeReturned(BaseModel):
    count: int
    items: list[RequestSummary]  # the first few


class Dashboard(BaseModel):
    totals: Totals
    counts: dict[PaymentStatus, int]
    # The unpaid ones whose payer says they paid. They are also counted as unpaid.
    claimed: int
    owing_count: int
    owing: list[RequestSummary]  # the first few
    collections: list[CollectionTotals]
    # For the whole organisation: a transfer that matches nobody belongs to no collection.
    review: ReviewWaiting
    last_import: LastImport | None
    # Paid here, but money went out with their code and no refund record explains it.
    maybe_returned: MaybeReturned


class CollectionReport(BaseModel):
    id: uuid.UUID
    title: str
    cliq_alias: str
    status: CollectionStatus
    totals: Totals
    owing_count: int
    items: list[RequestSummary]  # those who still owe come first


class Part(BaseModel):
    count: int = 0  # transfers
    amount: Total = ZERO


class AllocatedPart(Part):
    collection_id: uuid.UUID
    title: str
    on_cancelled: Total  # the part of `amount` that belongs to cancelled requests


class Reconciliation(BaseModel):
    """Every dinar of the incoming transfers is in exactly one part, so `difference` is 0.000."""

    incoming: Part
    allocated: list[AllocatedPart]
    partly_allocated: Part  # what is left of transfers that are allocated in part
    in_review: Part
    unmatched: Part
    dismissed: Part
    explained: Total
    difference: Total
    outgoing: Part


def _sum(value: ColumnExpressionArgument[Any], *where: ColumnElement[bool]) -> ColumnElement[Decimal]:
    return func.coalesce(func.sum(value).filter(*where), ZERO)


def _remaining(balance: Subquery) -> ColumnElement[Decimal]:
    return func.greatest(PaymentRequest.amount_due - balance.c.paid, ZERO, type_=Numeric(12, 3))


def _owes(balance: Subquery) -> ColumnElement[bool]:
    return PaymentRequest.cancelled_at.is_(None) & (balance.c.paid < PaymentRequest.amount_due)


def _money_columns(balance: Subquery) -> list[Label[Decimal]]:
    active = PaymentRequest.cancelled_at.is_(None)
    paid = balance.c.paid
    over = func.greatest(paid - PaymentRequest.amount_due, ZERO, type_=Numeric(12, 3))
    return [
        _sum(PaymentRequest.amount_due, active).label("expected"),
        _sum(paid, active).label("collected"),
        _sum(_remaining(balance), active).label("outstanding"),
        _sum(over, active).label("overpaid"),
        _sum(balance.c.refunded).label("refunded"),
        _sum(paid, PaymentRequest.cancelled_at.is_not(None)).label("paid_on_cancelled"),
    ]


def _find_collection(session: Session, organisation_id: uuid.UUID, collection_id: uuid.UUID) -> Collection:
    collection = session.scalar(
        select(Collection).where(
            Collection.id == collection_id, Collection.organisation_id == organisation_id
        )
    )
    if collection is None:
        raise not_found()
    return collection


def dashboard(session: Session, organisation_id: uuid.UUID, collection_id: uuid.UUID | None) -> Dashboard:
    requests = [PaymentRequest.organisation_id == organisation_id]
    collections = [Collection.organisation_id == organisation_id]
    if collection_id:
        _find_collection(session, organisation_id, collection_id)
        requests.append(PaymentRequest.collection_id == collection_id)
        collections.append(Collection.id == collection_id)

    balance = balances()
    statuses: tuple[PaymentStatus, ...] = get_args(PaymentStatus)
    totals = session.execute(
        select(
            *_money_columns(balance),
            # Prefixed, because the amounts already use the names overpaid and refunded.
            *(
                func.count().filter(has_status(balance, status)).label(f"count_{status}")
                for status in statuses
            ),
            func.count().filter(has_status(balance, "claimed")).label("claimed"),
            func.count().filter(_owes(balance)).label("owing"),
        )
        .select_from(PaymentRequest)
        .join(balance, balance.c.request_id == PaymentRequest.id)
        .where(*requests)
    ).one()
    owing = session.execute(
        summary_query(balance)
        .where(*requests, _owes(balance))
        .order_by(
            # Someone who says they paid has waited for an answer the longest.
            PaymentRequest.claimed_at.asc().nulls_last(),
            _remaining(balance).desc(),
            PaymentRequest.id,
        )
        .limit(OWING_ON_DASHBOARD)
    )
    by_collection = session.execute(
        select(Collection.id, Collection.title, Collection.status, *_money_columns(balance))
        .outerjoin(PaymentRequest, PaymentRequest.collection_id == Collection.id)
        .outerjoin(balance, balance.c.request_id == PaymentRequest.id)
        .where(*collections)
        .group_by(Collection.id)
        .order_by(
            case((Collection.status == "open", 0), (Collection.status == "draft", 1), else_=2),
            Collection.created_at.desc(),
        )
    )
    last_import = session.scalar(
        select(StatementImport)
        .where(
            StatementImport.organisation_id == organisation_id,
            StatementImport.status.not_in(["uploaded", "cancelled"]),
        )
        .order_by(StatementImport.created_at.desc())
        .limit(1)
    )
    return Dashboard(
        totals=Totals.model_validate(totals),
        counts={status: totals._mapping[f"count_{status}"] for status in statuses},
        claimed=totals.claimed,
        owing_count=totals.owing,
        owing=[summarise(*row) for row in owing],
        collections=[CollectionTotals.model_validate(row) for row in by_collection],
        review=_review_waiting(session, organisation_id),
        last_import=LastImport.model_validate(last_import) if last_import else None,
        maybe_returned=_maybe_returned(session, organisation_id, collection_id),
    )


def _maybe_returned(
    session: Session, organisation_id: uuid.UUID, collection_id: uuid.UUID | None
) -> MaybeReturned:
    """Requests with money that still counts as paid, although a later bank row sent money out with their code.

    Compares days, because many statements have no time. One row can name several codes, for a transfer that was split.
    It is explained when the refunds of all of them together cover it.
    """
    # shortcut: reads every outgoing note on each call; store the codes at import when statements reach 100,000 rows.
    outgoing = session.execute(
        select(Transaction.booked_at, Transaction.amount, Transaction.note).where(
            Transaction.organisation_id == organisation_id,
            Transaction.direction == "out",
            Transaction.note != "",
        )
    )
    rows = [
        (booked_at.astimezone(AMMAN).date(), amount, codes)
        for booked_at, amount, note in outgoing
        if (codes := find_codes(note))
    ]
    if not rows:
        return MaybeReturned(count=0, items=[])

    balance = balances()
    paid_since = (
        select(func.min(Transaction.booked_at))
        .join(Allocation, Allocation.transaction_id == Transaction.id)
        .where(Allocation.request_id == PaymentRequest.id, Allocation.reversed_at.is_(None))
        .correlate(PaymentRequest)
        .scalar_subquery()
    )
    named = {
        row.reference: row
        for row in session.execute(
            select(
                PaymentRequest.id,
                PaymentRequest.reference,
                PaymentRequest.collection_id,
                balance.c.paid,
                balance.c.refunded,
                paid_since.label("paid_since"),
            )
            .join(balance, balance.c.request_id == PaymentRequest.id)
            .where(
                PaymentRequest.organisation_id == organisation_id,
                PaymentRequest.reference.in_({code for _, _, codes in rows for code in codes}),
            )
        )
    }
    found = []
    for code, request in named.items():
        if request.paid <= 0 or collection_id not in (None, request.collection_id):
            continue
        since = request.paid_since.astimezone(AMMAN).date()
        later = [(amount, codes) for day, amount, codes in rows if code in codes and day >= since]
        together = {other for _, codes in later for other in codes if other in named}
        if sum((amount for amount, _ in later), ZERO) > sum((named[c].refunded for c in together), ZERO):
            found.append(request.id)
    shown = summaries(session, organisation_id, found)
    items = sorted(shown.values(), key=lambda item: (item.payer_name, item.id))
    return MaybeReturned(count=len(items), items=items[:RETURNED_ON_DASHBOARD])


def collection_report(
    session: Session, organisation_id: uuid.UUID, collection_id: uuid.UUID
) -> CollectionReport:
    collection = _find_collection(session, organisation_id, collection_id)
    balance = balances()
    in_collection = (
        PaymentRequest.organisation_id == organisation_id,
        PaymentRequest.collection_id == collection_id,
    )
    totals = session.execute(
        select(*_money_columns(balance), func.count().filter(_owes(balance)).label("owing"))
        .select_from(PaymentRequest)
        .join(balance, balance.c.request_id == PaymentRequest.id)
        .where(*in_collection)
    ).one()
    rows = session.execute(
        summary_query(balance)
        .where(*in_collection)
        .order_by(
            case((_owes(balance), 0), (PaymentRequest.cancelled_at.is_(None), 1), else_=2),
            PaymentRequest.payer_name,
            PaymentRequest.id,
        )
    )
    return CollectionReport(
        id=collection.id,
        title=collection.title,
        cliq_alias=collection.cliq_alias,
        status=collection.status,
        totals=Totals.model_validate(totals),
        owing_count=totals.owing,
        items=[summarise(*row) for row in rows],
    )


def _transfers(organisation_id: uuid.UUID, *where: ColumnElement[bool]) -> CTE:
    """Each transfer with `rest`, the money no request has, and `state`, the reason it has none."""
    allocated = func.coalesce(
        select(func.sum(Allocation.amount))
        .where(Allocation.transaction_id == Transaction.id, Allocation.reversed_at.is_(None))
        .correlate(Transaction)
        .scalar_subquery(),
        ZERO,
    )
    suggested = exists().where(
        MatchSuggestion.transaction_id == Transaction.id, MatchSuggestion.status == "open"
    )
    query = select(
        Transaction.id,
        Transaction.direction,
        Transaction.amount,
        (Transaction.amount - allocated).label("rest"),
        suggested.label("suggested"),
        case(
            (Transaction.dismissed_at.is_not(None), "dismissed"),
            (allocated > 0, "partly_allocated"),
            (suggested, "in_review"),
            else_="unmatched",
        ).label("state"),
    ).where(Transaction.organisation_id == organisation_id, *where)
    return query.cte("transfers")


def _review_waiting(session: Session, organisation_id: uuid.UUID) -> ReviewWaiting:
    waiting = _transfers(organisation_id, Transaction.direction == "in", Transaction.dismissed_at.is_(None))
    row = session.execute(
        select(
            func.count().filter(waiting.c.suggested).label("suggested"),
            func.count().filter(~waiting.c.suggested).label("unmatched"),
        )
        .select_from(waiting)
        .where(waiting.c.rest > 0)
    ).one()
    return ReviewWaiting(suggested=row.suggested, unmatched=row.unmatched)


def _amman_midnight(day: date) -> ColumnElement[datetime]:
    """PostgreSQL converts it, because not every image has a time zone database."""
    return func.timezone(
        "Asia/Amman", cast(datetime.combine(day, time.min), DateTime()), type_=DateTime(timezone=True)
    )


def reconciliation(
    session: Session, organisation_id: uuid.UUID, first_day: date | None, last_day: date | None
) -> Reconciliation:
    """Both days are included, in Amman time. Without them the report covers every imported statement."""
    if first_day and last_day and first_day > last_day:
        raise AppError(422, "invalid_period", "The first day is after the last day.")
    period = []
    if first_day:
        period.append(Transaction.booked_at >= _amman_midnight(first_day))
    if last_day:
        period.append(Transaction.booked_at < _amman_midnight(last_day + timedelta(days=1)))
    transfers = _transfers(organisation_id, *period)

    no_collection = (
        cast(null(), Uuid()).label("collection_id"),
        cast(null(), Text()).label("title"),
        cast(ZERO, Numeric(12, 3)).label("on_cancelled"),
    )
    # One statement reads one moment, so an allocation made meanwhile cannot open a false difference.
    # The parts are added up separately from the total: the difference is a real check, not a remainder.
    rows = session.execute(
        union_all(
            select(
                transfers.c.direction.label("part"),
                *no_collection,
                func.count().label("transfers"),
                func.sum(transfers.c.amount).label("amount"),
            ).group_by(transfers.c.direction),
            select(
                transfers.c.state,
                *no_collection,
                func.count(),
                func.sum(transfers.c.rest),
            )
            .where(transfers.c.direction == "in", transfers.c.rest != 0)
            .group_by(transfers.c.state),
            select(
                literal("allocated"),
                Collection.id,
                Collection.title,
                _sum(Allocation.amount, PaymentRequest.cancelled_at.is_not(None)),
                func.count(Allocation.transaction_id.distinct()),
                func.sum(Allocation.amount),
            )
            .select_from(Allocation)
            .join(transfers, transfers.c.id == Allocation.transaction_id)
            .join(PaymentRequest, PaymentRequest.id == Allocation.request_id)
            .join(Collection, Collection.id == PaymentRequest.collection_id)
            .where(Allocation.organisation_id == organisation_id, Allocation.reversed_at.is_(None))
            .group_by(Collection.id, Collection.title),
        ).order_by("title")
    ).all()

    parts = {row.part: Part(count=row.transfers, amount=row.amount) for row in rows if not row.collection_id}
    incoming = parts.get("in", Part())
    explained = sum((row.amount for row in rows if row.part not in ("in", "out")), ZERO)
    return Reconciliation(
        incoming=incoming,
        allocated=[
            AllocatedPart(
                collection_id=row.collection_id,
                title=row.title,
                count=row.transfers,
                amount=row.amount,
                on_cancelled=row.on_cancelled,
            )
            for row in rows
            if row.collection_id
        ],
        partly_allocated=parts.get("partly_allocated", Part()),
        in_review=parts.get("in_review", Part()),
        unmatched=parts.get("unmatched", Part()),
        dismissed=parts.get("dismissed", Part()),
        explained=explained,
        difference=incoming.amount - explained,
        outgoing=parts.get("out", Part()),
    )
