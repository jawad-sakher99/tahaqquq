"""The owner can export a collection's personal data and permanently delete it."""

import uuid
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, Select, Subquery, exists, func, or_, select, union, update
from sqlalchemy.orm import Session, aliased

from app.core.csv_export import write_csv
from app.core.errors import AppError
from app.core.money import format_money
from app.core.permissions import Permission
from app.models import Allocation, Collection, MatchSuggestion, PaymentRequest, RefundRecord, Transaction
from app.services import audit
from app.services.allocations import request_matching
from app.services.collections import find_collection
from app.services.organisations import hold_permission
from app.services.status import balances, payment_status

# The same in every language, and no sender name can resemble it.
DELETED_NAME = "—"

_HEADERS = (
    "Reference",
    "Payer name",
    "Phone",
    "Email",
    "Amount due (JOD)",
    "Paid (JOD)",
    "Status",
    "Sender names",
    "Transfer notes",
    "Refund notes",
)


def _linked_transfers(request_ids: Select[uuid.UUID]) -> Subquery:
    """(transaction_id, request_id): transfers that are or were confirmed for these requests, or suggested for them.

    Left out, because they say nothing about these payers: a suggestion for a pair that a person rejected, also when an
    older row of the pair was only replaced, and an undone confirmation or replaced suggestion for money that another
    request has now.
    """
    rejected, elsewhere = aliased(MatchSuggestion), aliased(Allocation)

    def money_is_elsewhere(link: type[Allocation | MatchSuggestion]) -> ColumnElement[bool]:
        return exists().where(
            elsewhere.transaction_id == link.transaction_id,
            elsewhere.request_id != link.request_id,
            elsewhere.reversed_at.is_(None),
        )

    return union(
        select(Allocation.transaction_id, Allocation.request_id).where(
            Allocation.request_id.in_(request_ids),
            or_(Allocation.reversed_at.is_(None), ~money_is_elsewhere(Allocation)),
        ),
        select(MatchSuggestion.transaction_id, MatchSuggestion.request_id).where(
            MatchSuggestion.request_id.in_(request_ids),
            ~exists().where(
                rejected.transaction_id == MatchSuggestion.transaction_id,
                rejected.request_id == MatchSuggestion.request_id,
                rejected.status == "rejected",
            ),
            or_(MatchSuggestion.status != "superseded", ~money_is_elsewhere(MatchSuggestion)),
        ),
    ).subquery("linked")


def empty_unneeded_texts(session: Session) -> int:
    """Finishes what delete_personal_data had to leave: texts that another collection needed then and needs no more.

    The daily clean-up calls it, for every organisation. No commit.
    """
    return _empty_texts(
        session,
        select(PaymentRequest.id)
        .join(Collection, Collection.id == PaymentRequest.collection_id)
        .where(Collection.personal_data_deleted_at.is_not(None)),
    )


def _empty_texts(session: Session, request_ids: Select[uuid.UUID]) -> int:
    """Empties sender and note of the transfers of these requests, whose collections lost their personal data.

    A transfer that is confirmed or suggested for a collection that still has its data keeps them.
    """
    # Confirming and matching lock the transaction row too. Locking first and updating in a second statement means the
    # update sees what was being saved at the same moment.
    transaction_ids = session.scalars(
        select(Transaction.id)
        .where(
            Transaction.id.in_(select(_linked_transfers(request_ids).c.transaction_id)),
            or_(Transaction.sender_name != "", Transaction.note != ""),
        )
        .order_by(Transaction.id)
        .with_for_update()
    ).all()
    needing = (
        select(PaymentRequest.id)
        .join(Collection, Collection.id == PaymentRequest.collection_id)
        .where(
            PaymentRequest.organisation_id == Transaction.organisation_id,
            Collection.personal_data_deleted_at.is_(None),
        )
        .correlate(Transaction)
    )
    still_needed = or_(
        exists().where(
            Allocation.transaction_id == Transaction.id,
            Allocation.reversed_at.is_(None),
            Allocation.request_id.in_(needing),
        ),
        exists().where(
            MatchSuggestion.transaction_id == Transaction.id,
            MatchSuggestion.status == "open",
            MatchSuggestion.request_id.in_(needing),
        ),
    )
    emptied = session.scalars(
        update(Transaction)
        .where(Transaction.id.in_(transaction_ids), ~still_needed)
        .values(sender_name="", note="")
        .returning(Transaction.id)
        .execution_options(synchronize_session=False)
    )
    return len(emptied.all())


def export_personal_data(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, collection_id: uuid.UUID
) -> bytes:
    """One row per payer, with everything that delete_personal_data would remove."""
    hold_permission(session, organisation_id, actor_id, Permission.MANAGE_ORGANISATION)
    collection = find_collection(session, organisation_id, collection_id)
    in_collection = (
        PaymentRequest.organisation_id == organisation_id,
        PaymentRequest.collection_id == collection.id,
    )
    senders: dict[uuid.UUID, list[str]] = defaultdict(list)
    notes: dict[uuid.UUID, list[str]] = defaultdict(list)
    refund_notes: dict[uuid.UUID, list[str]] = defaultdict(list)
    linked = _linked_transfers(select(PaymentRequest.id).where(*in_collection))
    transfers = session.execute(
        select(linked.c.request_id, Transaction.sender_name, Transaction.note)
        .join(Transaction, Transaction.id == linked.c.transaction_id)
        .where(Transaction.organisation_id == organisation_id)
        .order_by(Transaction.booked_at, Transaction.id)
    )
    for request_id, sender, note in transfers:
        senders[request_id].append(sender)
        notes[request_id].append(note)
    refunds = session.execute(
        select(RefundRecord.request_id, RefundRecord.note)
        .join(PaymentRequest, PaymentRequest.id == RefundRecord.request_id)
        .where(*in_collection)
        .order_by(RefundRecord.created_at, RefundRecord.id)
    )
    for request_id, note in refunds:
        refund_notes[request_id].append(note)

    balance = balances()
    payers = session.execute(
        select(PaymentRequest, balance.c.allocated, balance.c.refunded)
        .join(balance, balance.c.request_id == PaymentRequest.id)
        .where(*in_collection)
        .order_by(PaymentRequest.created_at, PaymentRequest.id)
    ).all()

    def joined(texts: list[str]) -> str:
        return " | ".join(text for text in texts if text)

    content = write_csv(
        _HEADERS,
        [
            (
                request.reference,
                request.payer_name,
                request.phone or "",
                request.email or "",
                format_money(request.amount_due),
                format_money(allocated - refunded),
                payment_status(
                    due=request.amount_due,
                    allocated=allocated,
                    refunded=refunded,
                    cancelled=request.cancelled_at is not None,
                ),
                joined(senders[request.id]),
                joined(notes[request.id]),
                joined(refund_notes[request.id]),
            )
            for request, allocated, refunded in payers
        ],
    )
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action="collection.personal_data_exported",
        target_type="collection",
        target_id=collection.id,
        after={"payers": len(payers)},
    )
    session.commit()
    return content


def delete_personal_data(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, collection_id: uuid.UUID, title: str
) -> None:
    """Cannot be undone. Amounts, reference codes, allocations and the audit log stay."""
    hold_permission(session, organisation_id, actor_id, Permission.MANAGE_ORGANISATION)
    collection = find_collection(session, organisation_id, collection_id, lock=True)
    if collection.personal_data_deleted_at:
        raise AppError(409, "personal_data_deleted", "Its personal data was already deleted.")
    if collection.status != "closed":
        raise AppError(409, "collection_not_closed", "Close the collection first.")
    if title.strip() != collection.title:
        raise AppError(422, "title_mismatch", "The typed title is not the title of this collection.")
    collection.personal_data_deleted_at = datetime.now(UTC)
    session.flush()

    request_ids = select(PaymentRequest.id).where(
        PaymentRequest.organisation_id == organisation_id, PaymentRequest.collection_id == collection.id
    )
    # Confirming locks the collection, so every confirmation for it is visible here and no new one can start.
    emptied = _empty_texts(session, request_ids)
    payers = session.scalars(
        update(PaymentRequest)
        .where(
            PaymentRequest.organisation_id == organisation_id, PaymentRequest.collection_id == collection.id
        )
        .values(
            payer_name=DELETED_NAME,
            phone=None,
            email=None,
            # No token has this hash, so the private links stop working.
            page_token_hash=func.concat("deleted:", PaymentRequest.id),
        )
        .returning(PaymentRequest.id)
        .execution_options(synchronize_session=False)
    ).all()
    # Both can quote a name: the reasons of a suggestion, and what the organiser typed about a refund.
    session.execute(
        update(MatchSuggestion)
        .where(
            MatchSuggestion.organisation_id == organisation_id, MatchSuggestion.request_id.in_(request_ids)
        )
        .values(reasons=[])
        .execution_options(synchronize_session=False)
    )
    session.execute(
        update(RefundRecord)
        .where(RefundRecord.organisation_id == organisation_id, RefundRecord.request_id.in_(request_ids))
        .values(note="")
        .execution_options(synchronize_session=False)
    )
    # Suggestions for transfers without a note no longer hold.
    request_matching(session, organisation_id)
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action="collection.personal_data_deleted",
        target_type="collection",
        target_id=collection.id,
        after={"payers": len(payers), "transactions": emptied},
    )
    session.commit()
