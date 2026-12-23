"""What a payer sees through a private link. There is no sign-in: whoever has the token has the page."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import Select, select, update
from sqlalchemy.orm import Session

from app.core.errors import not_found
from app.core.money import Money
from app.core.security import hash_token
from app.models import Collection, Organisation, PaymentRequest
from app.services import audit, rate_limit
from app.services.status import ZERO, PaymentStatus, balances, payment_status

# Tokens cannot be guessed, so these only limit load. They are generous because a whole campus or mobile
# network can share one address, and every open page asks three times a minute.
_WINDOW = timedelta(minutes=1)
_VIEWS_PER_WINDOW = 300
_CLAIMS_PER_WINDOW = 30

# "عبد الله" and "Abu Bakr" are one first name. Cutting them after the first word gives a wrong, even rude, one.
_NAME_PREFIXES = {"عبد", "أبو", "ابو", "أم", "ام", "abd", "abdul", "abdel", "abu", "umm"}


class PublicPayment(BaseModel):
    """Only what this payer needs. No ids, no contact details, no full name."""

    collection_title: str
    organisation_name: str
    payer_first_name: str
    amount_due: Money
    paid: Money
    remaining: Money
    cliq_alias: str
    reference: str
    status: PaymentStatus
    claimed_at: datetime | None
    is_open: bool


def first_name(full_name: str) -> str:
    words = full_name.split()
    length = 2 if words and words[0].lower() in _NAME_PREFIXES else 1
    return " ".join(words[:length])


def is_open(collection: Collection, now: datetime) -> bool:
    return (
        collection.status == "open"
        and (collection.opens_at is None or collection.opens_at <= now)
        and (collection.closes_at is None or now < collection.closes_at)
    )


def view_payment(session: Session, token: str, ip: str) -> PublicPayment:
    _limit(session, f"public-view:{ip}", _VIEWS_PER_WINDOW)
    return _read(session, token)


def claim_payment(session: Session, token: str, ip: str) -> PublicPayment:
    """Records that the payer says they paid. The status does not change: only the bank statement does that."""
    _limit(session, f"public-claim:{ip}", _CLAIMS_PER_WINDOW)
    now = datetime.now(UTC)
    # One conditional UPDATE, so pressing twice, even at the same moment, keeps the first time and one audit event.
    claimed = session.execute(
        update(PaymentRequest)
        .where(
            PaymentRequest.id.in_(_live_request_ids(token)),
            PaymentRequest.claimed_at.is_(None),
            PaymentRequest.cancelled_at.is_(None),
        )
        .values(claimed_at=now)
        .returning(PaymentRequest.id, PaymentRequest.organisation_id)
        .execution_options(synchronize_session=False)
    ).one_or_none()
    if claimed:
        audit.record(
            session,
            organisation_id=claimed.organisation_id,
            actor_id=None,
            action="payment_request.claimed",
            target_type="payment_request",
            target_id=claimed.id,
            before={"claimed_at": None},
            after={"claimed_at": now.isoformat()},
        )
        session.commit()
    return _read(session, token)


def _limit(session: Session, key: str, limit: int) -> None:
    rate_limit.hit(session, key, limit, _WINDOW)
    # Kept even when the link turns out to be wrong, otherwise the 404 would roll the count back.
    session.commit()


def _live_request_ids(token: str) -> Select[uuid.UUID]:
    """The request behind a token, or nothing once the owner has deleted the collection's personal data."""
    return (
        select(PaymentRequest.id)
        .join(Collection, Collection.id == PaymentRequest.collection_id)
        .where(
            PaymentRequest.page_token_hash == hash_token(token),
            Collection.personal_data_deleted_at.is_(None),
        )
    )


def _read(session: Session, token: str) -> PublicPayment:
    balance = balances()
    row = session.execute(
        select(PaymentRequest, Collection, Organisation.name, balance.c.allocated, balance.c.refunded)
        .join(Collection, Collection.id == PaymentRequest.collection_id)
        .join(Organisation, Organisation.id == PaymentRequest.organisation_id)
        .join(balance, balance.c.request_id == PaymentRequest.id)
        .where(PaymentRequest.id.in_(_live_request_ids(token)))
    ).one_or_none()
    if row is None:
        raise not_found()
    request, collection, organisation_name, allocated, refunded = row
    paid: Decimal = max(allocated - refunded, ZERO)
    return PublicPayment(
        collection_title=collection.title,
        organisation_name=organisation_name,
        payer_first_name=first_name(request.payer_name),
        amount_due=request.amount_due,
        paid=paid,
        remaining=max(request.amount_due - paid, ZERO),
        cliq_alias=collection.cliq_alias,
        reference=request.reference,
        status=payment_status(
            due=request.amount_due,
            allocated=allocated,
            refunded=refunded,
            cancelled=request.cancelled_at is not None,
        ),
        claimed_at=request.claimed_at,
        is_open=is_open(collection, datetime.now(UTC)),
    )
