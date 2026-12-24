import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.api.deps import Member, require
from app.core.db import SessionDep
from app.core.permissions import Permission
from app.models import WebhookDelivery, WebhookEndpoint
from app.models.system import DeliveryStatus
from app.services import webhooks
from app.services.safe_http import MAX_URL_LENGTH

router = APIRouter(prefix="/organisations/{organisation_id}", tags=["integrations"])

Integrator = Annotated[Member, Depends(require(Permission.MANAGE_INTEGRATIONS))]
Url = Annotated[str, Field(min_length=1, max_length=MAX_URL_LENGTH)]


class WebhookInput(BaseModel):
    url: Url


class WebhookChange(BaseModel):
    url: Url | None = None
    enabled: bool | None = None


class WebhookOut(BaseModel):
    id: uuid.UUID
    url: str
    enabled: bool
    created_at: datetime


class NewWebhook(BaseModel):
    webhook: WebhookOut
    # Signs every delivery. This is the only answer that holds it.
    secret: str


class WebhookList(BaseModel):
    items: list[WebhookOut]
    next_cursor: None = None


class DeliveryOut(BaseModel):
    id: uuid.UUID
    webhook_id: uuid.UUID
    event: str
    # The payment's code, so a person can find the delivery they are looking for.
    reference: str | None
    status: DeliveryStatus
    attempts: int
    response_code: int | None
    last_error: str | None
    created_at: datetime
    next_attempt_at: datetime | None
    delivered_at: datetime | None


class DeliveryListItem(DeliveryOut):
    url: str


class DeliveryPage(BaseModel):
    items: list[DeliveryListItem]
    next_cursor: uuid.UUID | None


def _out(endpoint: WebhookEndpoint) -> WebhookOut:
    return WebhookOut(
        id=endpoint.id,
        url=endpoint.url,
        enabled=endpoint.disabled_at is None,
        created_at=endpoint.created_at,
    )


def _delivery(delivery: WebhookDelivery) -> DeliveryOut:
    return DeliveryOut(
        id=delivery.id,
        webhook_id=delivery.endpoint_id,
        event=delivery.event,
        reference=delivery.payload["data"].get("reference"),
        status=delivery.status,
        attempts=delivery.attempts,
        response_code=delivery.response_code,
        last_error=delivery.last_error,
        created_at=delivery.created_at,
        next_attempt_at=delivery.next_attempt_at,
        delivered_at=delivery.delivered_at,
    )


@router.get("/webhooks")
def list_webhooks(member: Integrator, session: SessionDep) -> WebhookList:
    return WebhookList(items=[_out(e) for e in webhooks.list_endpoints(session, member.organisation_id)])


@router.post("/webhooks", status_code=201)
def create_webhook(
    body: WebhookInput, member: Integrator, session: SessionDep, response: Response
) -> NewWebhook:
    endpoint, secret = webhooks.create_endpoint(
        session, organisation_id=member.organisation_id, actor_id=member.user_id, url=body.url
    )
    response.headers["Cache-Control"] = "no-store"
    return NewWebhook(webhook=_out(endpoint), secret=secret)


@router.patch("/webhooks/{webhook_id}")
def update_webhook(
    webhook_id: uuid.UUID, body: WebhookChange, member: Integrator, session: SessionDep
) -> WebhookOut:
    endpoint = webhooks.update_endpoint(
        session,
        organisation_id=member.organisation_id,
        actor_id=member.user_id,
        endpoint_id=webhook_id,
        url=body.url,
        enabled=body.enabled,
    )
    return _out(endpoint)


@router.delete("/webhooks/{webhook_id}", status_code=204)
def delete_webhook(webhook_id: uuid.UUID, member: Integrator, session: SessionDep) -> None:
    webhooks.delete_endpoint(
        session, organisation_id=member.organisation_id, actor_id=member.user_id, endpoint_id=webhook_id
    )


@router.post("/webhooks/{webhook_id}/test", status_code=202)
def send_test_event(webhook_id: uuid.UUID, member: Integrator, session: SessionDep) -> DeliveryOut:
    return _delivery(webhooks.send_test(session, member.organisation_id, member.user_id, webhook_id))


@router.get("/webhook-deliveries")
def list_deliveries(member: Integrator, session: SessionDep, cursor: uuid.UUID | None = None) -> DeliveryPage:
    rows, next_cursor = webhooks.list_deliveries(session, member.organisation_id, cursor)
    items = [DeliveryListItem(**_delivery(delivery).model_dump(), url=url) for delivery, url in rows]
    return DeliveryPage(items=items, next_cursor=next_cursor)


@router.post("/webhook-deliveries/{delivery_id}/resend", status_code=202)
def resend_delivery(delivery_id: uuid.UUID, member: Integrator, session: SessionDep) -> DeliveryOut:
    return _delivery(webhooks.resend(session, member.organisation_id, member.user_id, delivery_id))
