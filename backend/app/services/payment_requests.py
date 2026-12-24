"""Payers of a collection: adding, listing, editing, cancelling and replacing the private link."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from psycopg.errors import UniqueViolation
from sqlalchemy import insert, or_, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, not_found
from app.core.money import format_money
from app.core.permissions import Permission
from app.core.security import hash_token, new_token
from app.matching.reference import find_codes, new_code
from app.models import Collection, PaymentRequest, PriceOption
from app.services import audit
from app.services.allocations import request_matching
from app.services.organisations import hold_permission
from app.services.payer_csv import normalise_phone, parse_payers, western_digits
from app.services.request_summary import RequestSummary, StatusFilter, has_status, summarise, summary_query
from app.services.status import ZERO, balances
from app.services.webhooks import emit_payment_changed

_REFERENCE_CONSTRAINT = "uq_payment_requests_organisation_id_reference"
_REFERENCE_ATTEMPTS = 5


def page_url(token: str) -> str:
    return f"{get_settings().public_url.rstrip('/')}/p/{token}"


def get_collection(session: Session, organisation_id: uuid.UUID, collection_id: uuid.UUID) -> Collection:
    collection = session.scalar(
        select(Collection).where(
            Collection.id == collection_id, Collection.organisation_id == organisation_id
        )
    )
    if collection is None:
        raise not_found()
    return collection


def list_requests(
    session: Session,
    *,
    organisation_id: uuid.UUID,
    collection_id: uuid.UUID,
    status: StatusFilter | None,
    search: str,
    search_contacts: bool,
    after: uuid.UUID | None,
    limit: int,
) -> tuple[list[tuple[RequestSummary, PaymentRequest]], uuid.UUID | None]:
    """One page in name order, and the id to continue after. Ids are used so that no name ends up in a URL."""
    get_collection(session, organisation_id, collection_id)
    balance = balances()
    query = summary_query(balance).where(
        PaymentRequest.organisation_id == organisation_id, PaymentRequest.collection_id == collection_id
    )
    if status:
        query = query.where(has_status(balance, status))
    if term := western_digits(search.replace("\0", "")).strip():
        matches = [
            PaymentRequest.payer_name.icontains(search.replace("\0", "").strip(), autoescape=True),
            PaymentRequest.reference.icontains(term, autoescape=True),
            PaymentRequest.reference.in_(find_codes(term)),
        ]
        # Without the permission a search would reveal, digit by digit, what the list masks.
        if search_contacts:
            matches.append(PaymentRequest.email.icontains(term, autoescape=True))
            matches.append(PaymentRequest.phone.contains(_phone_part(term), autoescape=True))
        query = query.where(or_(*matches))
    if after:
        last = session.execute(
            select(PaymentRequest.payer_name, PaymentRequest.id).where(
                PaymentRequest.id == after, PaymentRequest.organisation_id == organisation_id
            )
        ).one_or_none()
        if last is None:
            raise not_found()
        query = query.where(tuple_(PaymentRequest.payer_name, PaymentRequest.id) > tuple_(*last))
    query = query.order_by(PaymentRequest.payer_name, PaymentRequest.id).limit(limit + 1)
    rows = [
        (summarise(request, title, allocated, refunded), request)
        for request, title, allocated, refunded in session.execute(query)
    ]
    page = rows[:limit]
    return page, page[-1][1].id if len(rows) > limit else None


def _phone_part(term: str) -> str:
    """Phones are stored as +9627..., and people search for 07... or a few digits."""
    try:
        return normalise_phone(term)
    except ValueError:
        compact = "".join(term.split())
        return compact.removeprefix("0") or compact


def create_request(
    session: Session,
    *,
    collection: Collection,
    payer_name: str,
    phone: str | None,
    email: str | None,
    amount_due: Decimal | None,
    price_option_id: uuid.UUID | None,
    actor_id: uuid.UUID | None,
) -> tuple[PaymentRequest, str]:
    """Adds one payer and returns the page token, which cannot be read again later. The caller commits.

    Without an amount the price option gives it. With both, the amount wins, for a discount.
    """
    if actor_id:  # an API key has no role
        hold_permission(session, collection.organisation_id, actor_id, Permission.MANAGE_COLLECTIONS)
    _lock_for_new_payers(session, collection)
    if price_option_id:
        option = session.scalar(
            select(PriceOption).where(
                PriceOption.id == price_option_id,
                PriceOption.collection_id == collection.id,
                PriceOption.organisation_id == collection.organisation_id,
            )
        )
        if option is None:
            raise AppError(404, "price_option_unknown", "The price option is not part of this collection.")
        amount_due = amount_due or option.amount
    if amount_due is None:
        raise AppError(422, "amount_missing", "Send an amount or a price option.")
    [(row, token)] = _insert(
        session,
        collection,
        [
            {
                "payer_name": payer_name,
                "phone": phone,
                "email": email,
                "amount_due": amount_due,
                "price_option_id": price_option_id,
            }
        ],
    )
    request_matching(session, collection.organisation_id)
    audit.record(
        session,
        organisation_id=collection.organisation_id,
        actor_id=actor_id,
        action="payment_request.created",
        target_type="payment_request",
        target_id=row["id"],
        after={"collection_id": str(collection.id), "amount_due": format_money(amount_due)},
    )
    return session.get_one(PaymentRequest, row["id"]), token


def import_requests(
    session: Session, *, collection: Collection, content: bytes, actor_id: uuid.UUID
) -> tuple[list[tuple[dict[str, Any], str]], list[str]]:
    """Adds every payer of a CSV file or none. Returns (row, page token) pairs and the columns it did not use."""
    hold_permission(session, collection.organisation_id, actor_id, Permission.MANAGE_COLLECTIONS)
    _lock_for_new_payers(session, collection)
    options = session.scalars(
        select(PriceOption).where(
            PriceOption.collection_id == collection.id,
            PriceOption.organisation_id == collection.organisation_id,
        )
    )
    file = parse_payers(content, options)
    created = _insert(session, collection, [vars(row) for row in file.rows])
    total_due = sum((row.amount_due for row in file.rows), ZERO)
    request_matching(session, collection.organisation_id)
    audit.record(
        session,
        organisation_id=collection.organisation_id,
        actor_id=actor_id,
        action="payment_request.imported",
        target_type="collection",
        target_id=collection.id,
        after={"count": len(created), "total_due": format_money(total_due)},
    )
    session.commit()
    return created, file.ignored_columns


def update_request(
    session: Session,
    *,
    organisation_id: uuid.UUID,
    request_id: uuid.UUID,
    changes: dict[str, Any],
    actor_id: uuid.UUID,
) -> PaymentRequest:
    """The amount may change even after money was allocated: the status follows it and the audit log keeps both."""
    hold_permission(session, organisation_id, actor_id, Permission.MANAGE_COLLECTIONS)
    request = _lock_active(session, organisation_id, request_id)
    old_amount = request.amount_due
    changed = sorted(field for field, value in changes.items() if getattr(request, field) != value)
    if not changed:
        return request
    for field in changed:
        setattr(request, field, changes[field])
    if {"amount_due", "payer_name"} & set(changed):
        request_matching(session, organisation_id)
    if "amount_due" in changed:
        emit_payment_changed(session, organisation_id, [request.id])
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action="payment_request.updated",
        target_type="payment_request",
        target_id=request.id,
        before={"amount_due": format_money(old_amount)},
        # Names and contact details stay out of the log, so only the names of the fields are kept.
        after={"amount_due": format_money(request.amount_due), "changed": changed},
    )
    session.commit()
    return request


def cancel_request(
    session: Session, *, organisation_id: uuid.UUID, request_id: uuid.UUID, actor_id: uuid.UUID
) -> PaymentRequest:
    """Allocations stay: the money did arrive. New money for this code goes to review."""
    hold_permission(session, organisation_id, actor_id, Permission.MANAGE_COLLECTIONS)
    request = _lock_active(session, organisation_id, request_id)
    request.cancelled_at = datetime.now(UTC)
    request_matching(session, organisation_id)
    emit_payment_changed(session, organisation_id, [request.id])
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action="payment_request.cancelled",
        target_type="payment_request",
        target_id=request.id,
        before={"cancelled": False},
        after={"cancelled": True, "amount_due": format_money(request.amount_due)},
    )
    session.commit()
    return request


def replace_link(
    session: Session, *, organisation_id: uuid.UUID, request_id: uuid.UUID, actor_id: uuid.UUID
) -> str:
    """The new page token. The old link stops working at once."""
    hold_permission(session, organisation_id, actor_id, Permission.MANAGE_COLLECTIONS)
    request = _lock_active(session, organisation_id, request_id)
    token = new_token()
    request.page_token_hash = hash_token(token)
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action="payment_request.link_replaced",
        target_type="payment_request",
        target_id=request.id,
    )
    session.commit()
    return token


def _lock_active(session: Session, organisation_id: uuid.UUID, request_id: uuid.UUID) -> PaymentRequest:
    """Locks the collection before the request, the order in which deleting personal data takes them."""
    collection_id = session.scalar(
        select(PaymentRequest.collection_id).where(
            PaymentRequest.id == request_id, PaymentRequest.organisation_id == organisation_id
        )
    )
    if collection_id is None:
        raise not_found()
    _lock_collection(session, organisation_id, collection_id)
    request = session.scalar(
        select(PaymentRequest)
        .where(PaymentRequest.id == request_id, PaymentRequest.organisation_id == organisation_id)
        .with_for_update(key_share=True)
    )
    if request is None:
        raise not_found()
    if request.cancelled_at:
        raise AppError(409, "payment_request_cancelled", "This payment request is cancelled.")
    return request


def _lock_collection(session: Session, organisation_id: uuid.UUID, collection_id: uuid.UUID) -> Collection:
    """A shared lock: payers can be added side by side, but not while the collection closes or loses its data."""
    collection = session.scalar(
        select(Collection)
        .where(Collection.id == collection_id, Collection.organisation_id == organisation_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if collection is None:
        raise not_found()
    if collection.personal_data_deleted_at:
        raise AppError(409, "personal_data_deleted", "The personal data of this collection was deleted.")
    return collection


def _lock_for_new_payers(session: Session, collection: Collection) -> None:
    if _lock_collection(session, collection.organisation_id, collection.id).status == "closed":
        raise AppError(409, "collection_closed", "Open the collection again before you add payers.")


def _insert(
    session: Session, collection: Collection, payers: Sequence[dict[str, Any]]
) -> list[tuple[dict[str, Any], str]]:
    """Gives every payer an id, a reference code and a page token, and inserts them together."""
    created = []
    for payer in payers:
        token = new_token()
        row = {
            **payer,
            "id": uuid.uuid4(),
            "organisation_id": collection.organisation_id,
            "collection_id": collection.id,
            "page_token_hash": hash_token(token),
        }
        created.append((row, token))
    rows = [row for row, _ in created]
    for attempt in range(1, _REFERENCE_ATTEMPTS + 1):
        for row, code in zip(rows, _free_codes(session, collection.organisation_id, len(rows)), strict=True):
            row["reference"] = code
        try:
            # The savepoint keeps the rest of the transaction if someone else just took one of the codes.
            with session.begin_nested():
                # Without render_nulls every change between a filled and an empty phone starts a new statement.
                session.execute(insert(PaymentRequest).execution_options(render_nulls=True), rows)
            break
        except IntegrityError as error:
            taken = (
                isinstance(error.orig, UniqueViolation)
                and error.orig.diag.constraint_name == _REFERENCE_CONSTRAINT
            )
            if not taken or attempt == _REFERENCE_ATTEMPTS:
                raise
    return created


def _free_codes(session: Session, organisation_id: uuid.UUID, count: int) -> list[str]:
    codes: set[str] = set()
    while len(codes) < count:
        batch = {new_code() for _ in range(count - len(codes))}
        used = session.scalars(
            select(PaymentRequest.reference).where(
                PaymentRequest.organisation_id == organisation_id, PaymentRequest.reference.in_(batch)
            )
        )
        codes |= batch - set(used)
    return list(codes)
