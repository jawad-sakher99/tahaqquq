"""Every change to who gets the money of a bank row: confirm, split, reject, dismiss, undo, refund records.

Everyone who changes money takes locks in this order, so nobody waits in a circle:
the organisation's matching lock (only the matching job), the organisation, collections by id, transactions by id,
payment requests by id, the audit chain.
Amounts are read after the locks are held. The database triggers repeat the checks as the last guard.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import psycopg
from sqlalchemy import ColumnElement, case, exists, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, not_found
from app.core.money import format_money
from app.core.permissions import Permission
from app.jobs.queue import enqueue
from app.models import Allocation, Collection, Job, MatchSuggestion, PaymentRequest, RefundRecord, Transaction
from app.services import audit
from app.services.organisations import hold_permission
from app.services.status import ZERO, balances
from app.services.webhooks import emit_payment_changed

MATCH_JOB = "match_transactions"


def _exceeds_transaction() -> AppError:
    return AppError(
        409, "allocation_exceeds_transaction", "The amounts are more than what is left of the transfer."
    )


def _not_incoming() -> AppError:
    return AppError(409, "transaction_not_incoming", "Only incoming transfers can be confirmed.")


def _already_allocated() -> AppError:
    return AppError(409, "already_allocated", "This transfer is already confirmed. Undo that first.")


def _personal_data_deleted() -> AppError:
    return AppError(409, "personal_data_deleted", "The personal data of this collection was deleted.")


def _refund_id_used() -> AppError:
    return AppError(409, "refund_id_used", "This id already belongs to another refund record.")


_GUARD_ERRORS = {
    "allocation_total": _exceeds_transaction,
    "allocation_direction": _not_incoming,
    "allocation_organisation": not_found,
    # Two requests at the same moment with one id for different payments. The same payment waits at its lock.
    "pk_refund_records": _refund_id_used,
}


@dataclass(frozen=True)
class PaymentChange:
    """One change to a request's paid amount, with its audit event."""

    request_id: uuid.UUID
    event: audit.Entry


def save_payment_changes(
    session: Session,
    organisation_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    changes: Sequence[PaymentChange],
) -> None:
    """Every change to a request's paid amount ends here, after its rows were added to the session. No commit.

    Whoever must hear about changed payments is told from here, before the audit events, which take the last lock.
    """
    try:
        session.flush()
    except IntegrityError as exc:
        constraint = exc.orig.diag.constraint_name if isinstance(exc.orig, psycopg.Error) else None
        if constraint in _GUARD_ERRORS:
            raise _GUARD_ERRORS[constraint]() from exc
        raise
    request_matching(session, organisation_id)
    emit_payment_changed(session, organisation_id, {change.request_id for change in changes})
    audit.record_many(session, organisation_id, actor_id, [change.event for change in changes])


def request_matching(session: Session, organisation_id: uuid.UUID) -> None:
    """Queues a matching run, unless one is waiting that will see this transaction's changes.

    Locking the waiting job keeps workers away from it until this transaction commits.
    """
    waiting = session.scalar(
        select(Job.id)
        .where(
            Job.type == MATCH_JOB,
            Job.status == "queued",
            Job.attempts == 0,
            Job.payload["organisation_id"].astext == str(organisation_id),
        )
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if waiting is None:
        enqueue(session, MATCH_JOB, {"organisation_id": str(organisation_id)})


def allocated_amount() -> ColumnElement[Decimal]:
    """How much of a transaction is given to requests, as a column for a query on Transaction."""
    return func.coalesce(
        select(func.sum(Allocation.amount))
        .where(Allocation.transaction_id == Transaction.id, Allocation.reversed_at.is_(None))
        .correlate(Transaction)
        .scalar_subquery(),
        ZERO,
    )


def lock_collections(
    session: Session, organisation_id: uuid.UUID, request_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, Collection]:
    """Keeps the collections of these requests from closing or losing their personal data until the commit.

    A shared lock, so confirmations do not wait for each other. Take it before any transaction.
    """
    of_requests = select(PaymentRequest.collection_id).where(
        PaymentRequest.organisation_id == organisation_id, PaymentRequest.id.in_(set(request_ids))
    )
    collections = session.scalars(
        select(Collection)
        .where(Collection.organisation_id == organisation_id, Collection.id.in_(of_requests))
        .order_by(Collection.id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    return {collection.id: collection for collection in collections}


def _is_deleted(collections: dict[uuid.UUID, Collection]) -> bool:
    return any(collection.personal_data_deleted_at for collection in collections.values())


def lock_requests(
    session: Session, organisation_id: uuid.UUID, request_ids: Iterable[uuid.UUID]
) -> set[uuid.UUID]:
    """Locks the organisation's requests and returns the ids that exist. Lock their transactions first.

    FOR NO KEY UPDATE, because a full lock would also block others from inserting rows that only refer to the request,
    and those inserts do not follow the lock order.
    """
    return set(
        session.scalars(
            select(PaymentRequest.id)
            .where(PaymentRequest.organisation_id == organisation_id, PaymentRequest.id.in_(set(request_ids)))
            .order_by(PaymentRequest.id)
            .with_for_update(key_share=True)
        )
    )


def _lock_transaction(
    session: Session, organisation_id: uuid.UUID, transaction_id: uuid.UUID
) -> tuple[Transaction, Decimal]:
    """The locked transaction and what is left of it."""
    transaction = session.scalar(
        select(Transaction)
        .where(Transaction.organisation_id == organisation_id, Transaction.id == transaction_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if transaction is None:
        raise not_found()
    # A separate query: one that waited for the lock would still use the sum from before the wait.
    allocated = session.scalar(select(allocated_amount()).where(Transaction.id == transaction_id)) or ZERO
    return transaction, transaction.amount - allocated


def _has_active_pair(
    session: Session, organisation_id: uuid.UUID, transaction_id: uuid.UUID, request_ids: set[uuid.UUID]
) -> bool:
    """Whether one of the requests has money of this transaction. Lock the transaction first."""
    pair = exists().where(
        Allocation.organisation_id == organisation_id,
        Allocation.transaction_id == transaction_id,
        Allocation.request_id.in_(request_ids),
        Allocation.reversed_at.is_(None),
    )
    return bool(session.scalar(select(pair)))


def _request_balance(
    session: Session, organisation_id: uuid.UUID, request_id: uuid.UUID
) -> tuple[Decimal, Decimal]:
    """Allocated and refunded."""
    balance = balances()
    row = session.execute(
        select(balance.c.allocated, balance.c.refunded).where(
            balance.c.organisation_id == organisation_id, balance.c.request_id == request_id
        )
    ).one()
    return row.allocated, row.refunded


def add_allocations(
    session: Session,
    organisation_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    shares: Iterable[tuple[uuid.UUID, uuid.UUID, Decimal]],
) -> list[uuid.UUID]:
    """Saves (transaction, request, amount) shares the caller has checked under locks. No actor means automatic."""
    allocations = [
        Allocation(
            id=uuid.uuid4(),
            organisation_id=organisation_id,
            transaction_id=transaction_id,
            request_id=request_id,
            amount=amount,
            source="manual" if actor_id else "auto",
            created_by=actor_id,
        )
        for transaction_id, request_id, amount in shares
    ]
    session.add_all(allocations)
    changes = [
        PaymentChange(
            a.request_id, audit.Entry("allocation.created", "allocation", a.id, after=_allocation_facts(a))
        )
        for a in allocations
    ]
    save_payment_changes(session, organisation_id, actor_id, changes)
    return [allocation.id for allocation in allocations]


def _allocation_facts(allocation: Allocation) -> dict[str, Any]:
    return {
        "transaction_id": str(allocation.transaction_id),
        "request_id": str(allocation.request_id),
        "amount": format_money(allocation.amount),
        "source": allocation.source,
    }


def confirm(
    session: Session,
    organisation_id: uuid.UUID,
    actor_id: uuid.UUID,
    transaction_id: uuid.UUID,
    shares: Sequence[tuple[uuid.UUID, Decimal]],
) -> list[uuid.UUID]:
    """A person gives the transfer to one request, or splits it. All shares are saved or none.

    A person may also pay a cancelled, closed or already paid request: the money did arrive. Only a collection
    whose personal data was deleted takes nothing more.
    """
    hold_permission(session, organisation_id, actor_id, Permission.REVIEW)
    request_ids = {request_id for request_id, _ in shares}
    if len(request_ids) != len(shares):
        raise AppError(422, "duplicate_request", "The same payment is in the list twice.")
    collections = lock_collections(session, organisation_id, request_ids)
    if _is_deleted(collections):
        # The transfer would bring a name back to a collection whose names were deleted for good.
        raise _personal_data_deleted()
    transaction, remaining = _lock_transaction(session, organisation_id, transaction_id)
    if transaction.direction != "in":
        raise _not_incoming()
    if transaction.dismissed_at is not None:
        raise AppError(409, "transaction_dismissed", "This transfer was dismissed. Restore it first.")
    if lock_requests(session, organisation_id, request_ids) != request_ids:
        raise not_found()
    # Refusing a second share for the same pair stops a double click from counting an instalment twice.
    if remaining <= 0 or _has_active_pair(session, organisation_id, transaction_id, request_ids):
        raise _already_allocated()
    remaining -= sum((amount for _, amount in shares), ZERO)
    if remaining < 0:
        raise _exceeds_transaction()

    # Suggestions that no longer fit into the rest are closed. With nothing left, that is all of them.
    session.execute(
        update(MatchSuggestion)
        .where(
            MatchSuggestion.organisation_id == organisation_id,
            MatchSuggestion.transaction_id == transaction_id,
            MatchSuggestion.status == "open",
        )
        .values(
            status=case(
                (MatchSuggestion.request_id.in_(request_ids), "accepted"),
                (MatchSuggestion.amount > remaining, "superseded"),
                else_="open",
            )
        )
        .execution_options(synchronize_session=False)
    )
    ids = add_allocations(
        session,
        organisation_id,
        actor_id,
        [(transaction_id, request_id, amount) for request_id, amount in shares],
    )
    session.commit()
    return ids


def reverse(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, allocation_id: uuid.UUID
) -> None:
    """Undo. The allocation stays as reversed, and its money returns to the review queue."""
    hold_permission(session, organisation_id, actor_id, Permission.REVIEW)
    allocation = session.scalar(
        select(Allocation).where(
            Allocation.organisation_id == organisation_id, Allocation.id == allocation_id
        )
    )
    if allocation is None:
        raise not_found()
    transaction, remaining = _lock_transaction(session, organisation_id, allocation.transaction_id)
    lock_requests(session, organisation_id, [allocation.request_id])
    session.refresh(allocation)  # someone else may have reversed it while this one waited
    if allocation.reversed_at is not None:
        raise AppError(409, "already_reversed", "This confirmation was already undone.")
    allocated, refunded = _request_balance(session, organisation_id, allocation.request_id)
    if allocated - allocation.amount < refunded:
        # A refund says that this money arrived and went back. Without the allocation, paid would be negative.
        raise AppError(
            409,
            "refund_depends_on_allocation",
            "A refund was recorded for this money, so it cannot be undone.",
        )

    allocation.reversed_at = datetime.now(UTC)
    allocation.reversed_by = actor_id
    dismissed = transaction.dismissed_at
    transaction.dismissed_at = None
    transaction.dismissed_by = None
    # The suggestion returns at once, so the transfer does not look unmatched until the next matching run.
    session.execute(
        update(MatchSuggestion)
        .where(
            MatchSuggestion.organisation_id == organisation_id,
            MatchSuggestion.transaction_id == allocation.transaction_id,
            MatchSuggestion.request_id == allocation.request_id,
            MatchSuggestion.status == "accepted",
        )
        .values(
            status=case((MatchSuggestion.amount <= remaining + allocation.amount, "open"), else_="superseded")
        )
        .execution_options(synchronize_session=False)
    )
    facts = _allocation_facts(allocation)
    changes = [
        PaymentChange(
            allocation.request_id,
            audit.Entry(
                "allocation.reversed",
                "allocation",
                allocation.id,
                before={**facts, "reversed": False},
                after={**facts, "reversed": True},
            ),
        )
    ]
    save_payment_changes(session, organisation_id, actor_id, changes)
    if dismissed is not None:
        _record_dismissal(session, organisation_id, actor_id, transaction.id, dismissed=False)
    session.commit()


def record_refund(
    session: Session,
    organisation_id: uuid.UUID,
    actor_id: uuid.UUID,
    request_id: uuid.UUID,
    refund_id: uuid.UUID,
    amount: Decimal,
    note: str,
) -> RefundRecord:
    """Notes that the organiser returned money outside Tahaqquq, never more than what was paid.

    The form makes the id, so a second click or a repeated request returns the first record and adds nothing.
    """
    hold_permission(session, organisation_id, actor_id, Permission.REVIEW)
    deleted = _is_deleted(lock_collections(session, organisation_id, [request_id]))
    if not lock_requests(session, organisation_id, [request_id]):
        raise not_found()
    # After the lock, so that the second of two clicks sees what the first one saved.
    known = session.get(RefundRecord, refund_id)
    if known is not None:
        # Deleting personal data empties the note, so it can no longer be compared.
        same_note = deleted or known.note == note
        if not same_note or (known.organisation_id, known.request_id, known.amount) != (
            organisation_id,
            request_id,
            amount,
        ):
            raise _refund_id_used()
        return known
    if deleted and note:
        raise _personal_data_deleted()  # the note can name the payer; without one the refund is still recorded
    allocated, refunded = _request_balance(session, organisation_id, request_id)
    if amount > allocated - refunded:
        raise AppError(409, "refund_exceeds_paid", "The refund is more than what was paid.")
    refund = RefundRecord(
        id=refund_id,
        organisation_id=organisation_id,
        request_id=request_id,
        amount=amount,
        note=note,
        created_by=actor_id,
    )
    session.add(refund)
    facts = {"request_id": str(request_id), "amount": format_money(amount)}
    save_payment_changes(
        session,
        organisation_id,
        actor_id,
        [PaymentChange(request_id, audit.Entry("refund.recorded", "refund_record", refund.id, after=facts))],
    )
    session.commit()
    return refund


def reject(
    session: Session,
    organisation_id: uuid.UUID,
    actor_id: uuid.UUID,
    transaction_id: uuid.UUID,
    request_ids: set[uuid.UUID],
) -> None:
    """Remembers that these requests do not belong to the transfer. Rejecting twice is fine."""
    hold_permission(session, organisation_id, actor_id, Permission.REVIEW)
    _lock_transaction(session, organisation_id, transaction_id)
    if _has_active_pair(session, organisation_id, transaction_id, request_ids):
        # Someone or the matching job was faster. Success here would hide that the money still counts.
        raise _already_allocated()
    suggestions = session.scalars(
        select(MatchSuggestion)
        .where(
            MatchSuggestion.organisation_id == organisation_id,
            MatchSuggestion.transaction_id == transaction_id,
            MatchSuggestion.request_id.in_(request_ids),
            # superseded: matching may have replaced the suggestion while the person was looking at it.
            MatchSuggestion.status.in_(("open", "superseded", "rejected")),
        )
        .order_by(
            case((MatchSuggestion.status == "rejected", 0), (MatchSuggestion.status == "open", 1), else_=2),
            MatchSuggestion.created_at.desc(),
        )
    ).all()
    chosen: dict[uuid.UUID, MatchSuggestion] = {}
    for suggestion in suggestions:
        chosen.setdefault(suggestion.request_id, suggestion)
    if chosen.keys() != request_ids:
        raise not_found()
    rejected = [suggestion for suggestion in chosen.values() if suggestion.status != "rejected"]
    if not rejected:
        return
    for suggestion in rejected:
        suggestion.status = "rejected"
    request_matching(session, organisation_id)
    events = [
        audit.Entry(
            "suggestion.rejected",
            "match_suggestion",
            suggestion.id,
            after={
                "transaction_id": str(transaction_id),
                "request_id": str(suggestion.request_id),
                "rule": suggestion.rule,
            },
        )
        for suggestion in rejected
    ]
    audit.record_many(session, organisation_id, actor_id, events)
    session.commit()


def dismiss(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, transaction_id: uuid.UUID
) -> None:
    """The transfer, or what is left of it, has nothing to do with any collection."""
    hold_permission(session, organisation_id, actor_id, Permission.REVIEW)
    transaction, remaining = _lock_transaction(session, organisation_id, transaction_id)
    if transaction.direction != "in":
        raise _not_incoming()
    if transaction.dismissed_at is not None:
        return
    if remaining <= 0:
        raise _already_allocated()
    transaction.dismissed_at = datetime.now(UTC)
    transaction.dismissed_by = actor_id
    session.execute(
        update(MatchSuggestion)
        .where(
            MatchSuggestion.organisation_id == organisation_id,
            MatchSuggestion.transaction_id == transaction_id,
            MatchSuggestion.status == "open",
        )
        .values(status="superseded")
        .execution_options(synchronize_session=False)
    )
    request_matching(session, organisation_id)
    _record_dismissal(session, organisation_id, actor_id, transaction_id, dismissed=True)
    session.commit()


def restore(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, transaction_id: uuid.UUID
) -> None:
    hold_permission(session, organisation_id, actor_id, Permission.REVIEW)
    transaction, _ = _lock_transaction(session, organisation_id, transaction_id)
    if transaction.dismissed_at is None:
        return
    transaction.dismissed_at = None
    transaction.dismissed_by = None
    request_matching(session, organisation_id)
    _record_dismissal(session, organisation_id, actor_id, transaction_id, dismissed=False)
    session.commit()


def _record_dismissal(
    session: Session,
    organisation_id: uuid.UUID,
    actor_id: uuid.UUID,
    transaction_id: uuid.UUID,
    *,
    dismissed: bool,
) -> None:
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action="transaction.dismissed" if dismissed else "transaction.restored",
        target_type="transaction",
        target_id=transaction_id,
        before={"dismissed": not dismissed},
        after={"dismissed": dismissed},
    )
