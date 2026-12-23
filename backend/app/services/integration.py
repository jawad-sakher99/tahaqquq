"""What another system may do with an API key, always inside the key's own organisation."""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.money import format_money
from app.models import ApiKey
from app.services import idempotency, payment_requests
from app.services.request_summary import RequestSummary, summaries


def create_payment_request(
    session: Session,
    api_key: ApiKey,
    *,
    idempotency_key: str,
    collection_id: uuid.UUID,
    payer_name: str,
    phone: str | None,
    email: str | None,
    amount_due: Decimal | None,
    price_option_id: uuid.UUID | None,
) -> dict[str, Any]:
    """The request, its events and the stored answer are one transaction. A failed call leaves the key unused."""
    wanted = {
        "collection_id": str(collection_id),
        "payer_name": payer_name,
        "phone": phone,
        "email": email,
        "amount_due": format_money(amount_due) if amount_due is not None else None,
        "price_option_id": str(price_option_id) if price_option_id else None,
    }
    row, is_first = idempotency.claim(session, api_key, idempotency_key, wanted)
    if not is_first:
        return {**(row.response or {}), "page_url": None}

    collection = payment_requests.get_collection(session, api_key.organisation_id, collection_id)
    request, token = payment_requests.create_request(
        session,
        collection=collection,
        payer_name=payer_name,
        phone=phone,
        email=email,
        amount_due=amount_due,
        price_option_id=price_option_id,
        actor_id=None,
    )
    summary = summaries(session, api_key.organisation_id, [request.id])[request.id]
    # No name, contact detail or private link: deleting a collection's personal data does not clear this row.
    row.response = {
        "id": str(summary.id),
        "collection_id": str(summary.collection_id),
        "reference": summary.reference,
        "status": summary.status,
        "amount_due": format_money(summary.amount_due),
        "paid": format_money(summary.paid),
        "remaining": format_money(summary.remaining),
    }
    session.commit()
    return {**row.response, "page_url": payment_requests.page_url(token)}


def find_payment_request(session: Session, api_key: ApiKey, request_id: uuid.UUID) -> RequestSummary | None:
    return summaries(session, api_key.organisation_id, [request_id]).get(request_id)
