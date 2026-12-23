"""The public API for other systems. It accepts an API key and nothing else: no cookies, so CSRF cannot happen."""

import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.api.deps import client_ip
from app.api.payment_requests import NewPaymentRequest
from app.core.db import SessionDep
from app.core.errors import AppError, not_found
from app.core.money import Money
from app.models import ApiKey
from app.services import api_keys, integration
from app.services.api_keys import Scope
from app.services.status import PaymentStatus

router = APIRouter(prefix="/v1", tags=["public API"])

_bearer = HTTPBearer(auto_error=False, description="An API key: tq_...")


def require_scope(scope: Scope) -> Callable[..., ApiKey]:
    def dependency(
        request: Request,
        session: SessionDep,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    ) -> ApiKey:
        token = credentials.credentials if credentials else ""
        key = api_keys.authenticate(session, token, client_ip(request))
        if scope not in key.scopes:
            raise AppError(403, "scope_missing", f"This API key does not have the scope {scope}.")
        return key

    return dependency


Writer = Annotated[ApiKey, Depends(require_scope("payment_requests:write"))]
Reader = Annotated[ApiKey, Depends(require_scope("payment_requests:read"))]


class PaymentRequestOut(BaseModel):
    id: uuid.UUID
    collection_id: uuid.UUID
    reference: str
    status: PaymentStatus
    amount_due: Money
    paid: Money
    remaining: Money


class CreatedPaymentRequest(PaymentRequestOut):
    # The payer's private page. Null when a call is repeated, because the link is not stored.
    page_url: str | None


@router.post("/collections/{collection_id}/payment-requests", status_code=201)
def create_payment_request(
    collection_id: uuid.UUID,
    body: NewPaymentRequest,
    key: Writer,
    session: SessionDep,
    response: Response,
    idempotency_key: Annotated[str, Header(min_length=1, max_length=255)],
) -> CreatedPaymentRequest:
    """Repeating a call with the same Idempotency-Key returns the first answer without `page_url`, and creates nothing."""
    response.headers["Cache-Control"] = "no-store"
    answer: dict[str, Any] = integration.create_payment_request(
        session,
        key,
        idempotency_key=idempotency_key,
        collection_id=collection_id,
        payer_name=body.payer_name,
        phone=body.phone,
        email=body.email,
        amount_due=body.amount_due,
        price_option_id=body.price_option_id,
    )
    return CreatedPaymentRequest.model_validate(answer)


@router.get("/payment-requests/{request_id}")
def get_payment_request(request_id: uuid.UUID, key: Reader, session: SessionDep) -> PaymentRequestOut:
    summary = integration.find_payment_request(session, key, request_id)
    if summary is None:
        raise not_found()
    return PaymentRequestOut.model_validate(summary, from_attributes=True)
