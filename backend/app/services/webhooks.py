"""Tells other systems when a payment changed: signed, retried for about a day, and safe to receive twice.

A delivery row and its job are written in the transaction that changed the payment, so neither exists alone.
"""

import hashlib
import hmac
import json
import logging
import secrets
import time
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import exists, select, tuple_
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker
from app.core.errors import AppError, not_found
from app.core.metrics import count_webhook
from app.core.money import format_money
from app.core.permissions import Permission
from app.jobs.queue import enqueue, handler
from app.models import WebhookDelivery, WebhookEndpoint
from app.services import audit, rate_limit, safe_http
from app.services.encryption import decrypt, encrypt
from app.services.organisations import hold_permission, lock_for
from app.services.request_summary import summaries

logger = logging.getLogger(__name__)

PAYMENT_UPDATED = "payment.updated"
TEST = "test"

MAX_ENDPOINTS = 5
PAGE_SIZE = 50
MANUAL_SENDS_PER_MINUTE = 20
# After the first attempt. Together about 25 hours.
RETRY_DELAYS = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=30),
    timedelta(hours=2),
    timedelta(hours=6),
    timedelta(hours=16),
)

_SECRET_PURPOSE = "webhook-secret"  # noqa: S105  (the name of a key, not a key)


# Endpoints


def _check_url(url: str) -> str:
    """Refuses a bad address while the user is still looking at it. Every delivery checks it again."""
    try:
        parsed = safe_http.parse_url(url)
        safe_http.resolve(
            parsed.raw_host.decode("ascii"), parsed.port or (443 if parsed.scheme == "https" else 80)
        )
    except safe_http.UnsafeUrl as error:
        raise AppError(
            422, "webhook_url_invalid", "Use an https:// address on port 443 or 8443, without a user name."
        ) from error
    except safe_http.AddressRefused as error:
        raise AppError(
            422, "webhook_address_refused", "The address is unknown or not on the public internet."
        ) from error
    return str(parsed)


def get_endpoint(
    session: Session, organisation_id: uuid.UUID, endpoint_id: uuid.UUID, *, lock: bool = False
) -> WebhookEndpoint:
    query = select(WebhookEndpoint).where(
        WebhookEndpoint.id == endpoint_id, WebhookEndpoint.organisation_id == organisation_id
    )
    endpoint = session.scalar(query.with_for_update() if lock else query)
    if endpoint is None:
        raise not_found()
    return endpoint


def list_endpoints(session: Session, organisation_id: uuid.UUID) -> list[WebhookEndpoint]:
    return list(
        session.scalars(
            select(WebhookEndpoint)
            .where(WebhookEndpoint.organisation_id == organisation_id)
            .order_by(WebhookEndpoint.created_at, WebhookEndpoint.id)
        )
    )


def create_endpoint(
    session: Session, *, organisation_id: uuid.UUID, actor_id: uuid.UUID, url: str
) -> tuple[WebhookEndpoint, str]:
    """The string is the signing secret. It is shown once."""
    checked = _check_url(url)  # before the lock, because it waits for DNS
    lock_for(session, organisation_id, actor_id, Permission.MANAGE_INTEGRATIONS)
    if len(list_endpoints(session, organisation_id)) >= MAX_ENDPOINTS:
        raise AppError(409, "webhook_limit", "Delete a webhook you no longer use first.")
    secret = "whsec_" + secrets.token_urlsafe(32)
    endpoint = WebhookEndpoint(
        id=uuid.uuid4(),
        organisation_id=organisation_id,
        url=checked,
        secret_encrypted=encrypt(_SECRET_PURPOSE, secret),
        events=[PAYMENT_UPDATED],
        created_by=actor_id,
    )
    session.add(endpoint)
    # The address stays out of the audit log: some systems put a token in it.
    _audit(session, endpoint, actor_id, "webhook.created", after={"enabled": True})
    session.commit()
    return endpoint, secret


def update_endpoint(
    session: Session,
    *,
    organisation_id: uuid.UUID,
    actor_id: uuid.UUID,
    endpoint_id: uuid.UUID,
    url: str | None,
    enabled: bool | None,
) -> WebhookEndpoint:
    checked = _check_url(url) if url is not None else None
    lock_for(session, organisation_id, actor_id, Permission.MANAGE_INTEGRATIONS)
    endpoint = get_endpoint(session, organisation_id, endpoint_id, lock=True)
    was_enabled = endpoint.disabled_at is None
    url_changed = checked is not None and checked != endpoint.url
    if checked is not None:
        endpoint.url = checked
    if enabled is not None and enabled != was_enabled:
        endpoint.disabled_at = None if enabled else datetime.now(UTC)
    is_enabled = endpoint.disabled_at is None
    if url_changed or is_enabled != was_enabled:
        _audit(
            session,
            endpoint,
            actor_id,
            "webhook.updated",
            before={"enabled": was_enabled},
            after={"enabled": is_enabled, "url_changed": url_changed},
        )
    session.commit()
    return endpoint


def delete_endpoint(
    session: Session, *, organisation_id: uuid.UUID, actor_id: uuid.UUID, endpoint_id: uuid.UUID
) -> None:
    """Its delivery log goes with it, and waiting jobs find nothing to send."""
    lock_for(session, organisation_id, actor_id, Permission.MANAGE_INTEGRATIONS)
    endpoint = get_endpoint(session, organisation_id, endpoint_id, lock=True)
    session.delete(endpoint)
    _audit(session, endpoint, actor_id, "webhook.deleted")
    session.commit()


def _audit(
    session: Session,
    endpoint: WebhookEndpoint,
    actor_id: uuid.UUID,
    action: str,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    audit.record(
        session,
        organisation_id=endpoint.organisation_id,
        actor_id=actor_id,
        action=action,
        target_type="webhook",
        target_id=endpoint.id,
        before=before,
        after=after,
    )


# Events


def emit_payment_changed(
    session: Session, organisation_id: uuid.UUID, request_ids: Iterable[uuid.UUID]
) -> None:
    """Call it after changing allocations, refunds or a request, in the same transaction. It does not commit."""
    session.flush()
    endpoints = session.scalars(
        select(WebhookEndpoint).where(
            WebhookEndpoint.organisation_id == organisation_id, WebhookEndpoint.disabled_at.is_(None)
        )
    ).all()
    if not endpoints:
        return
    for request in summaries(session, organisation_id, request_ids).values():
        # Ids and amounts only. Names and contact details never leave through a webhook.
        data = {
            "payment_request_id": str(request.id),
            "collection_id": str(request.collection_id),
            "reference": request.reference,
            "amount_due": format_money(request.amount_due),
            "paid": format_money(request.paid),
            "remaining": format_money(request.remaining),
            "status": request.status,
        }
        for endpoint in endpoints:
            _add_delivery(session, endpoint, PAYMENT_UPDATED, data)


def send_test(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, endpoint_id: uuid.UUID
) -> WebhookDelivery:
    # First, because it commits and would let go of the locks.
    _limit_manual_sends(session, organisation_id)
    hold_permission(session, organisation_id, actor_id, Permission.MANAGE_INTEGRATIONS)
    endpoint = get_endpoint(session, organisation_id, endpoint_id)
    _check_enabled(endpoint)
    delivery = _add_delivery(session, endpoint, TEST, {"message": "Tahaqquq can reach this address."})
    session.commit()
    return delivery


def resend(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, delivery_id: uuid.UUID
) -> WebhookDelivery:
    """Sends the same event, with the same id, now. The endpoint must ignore an id it has already handled."""
    # First, because it commits and would let go of the locks.
    _limit_manual_sends(session, organisation_id)
    hold_permission(session, organisation_id, actor_id, Permission.MANAGE_INTEGRATIONS)
    delivery = session.scalar(
        select(WebhookDelivery)
        .where(WebhookDelivery.id == delivery_id, WebhookDelivery.organisation_id == organisation_id)
        .with_for_update()
    )
    if delivery is None:
        raise not_found()
    _check_enabled(get_endpoint(session, organisation_id, delivery.endpoint_id))
    if delivery.status != "pending":
        delivery.status = "pending"
        delivery.attempts = 0
        delivery.delivered_at = None
    delivery.next_attempt_at = datetime.now(UTC)
    # If it was already waiting, the earlier job finds a higher attempt number later and does nothing.
    _enqueue(session, delivery, manual=True)
    session.commit()
    return delivery


def _limit_manual_sends(session: Session, organisation_id: uuid.UUID) -> None:
    rate_limit.hit(session, f"webhook-send:{organisation_id}", MANUAL_SENDS_PER_MINUTE, timedelta(minutes=1))


def _check_enabled(endpoint: WebhookEndpoint) -> None:
    if endpoint.disabled_at is not None:
        raise AppError(409, "webhook_disabled", "Turn the webhook on first.")


def _add_delivery(
    session: Session, endpoint: WebhookEndpoint, event: str, data: dict[str, Any]
) -> WebhookDelivery:
    now = datetime.now(UTC)
    delivery_id = uuid.uuid4()
    delivery = WebhookDelivery(
        id=delivery_id,
        organisation_id=endpoint.organisation_id,
        endpoint_id=endpoint.id,
        event=event,
        payload={"id": str(delivery_id), "type": event, "created_at": now.isoformat(), "data": data},
        status="pending",
        attempts=0,
        next_attempt_at=now,
        created_at=now,
    )
    session.add(delivery)
    _enqueue(session, delivery, manual=event == TEST)
    return delivery


def _enqueue(session: Session, delivery: WebhookDelivery, *, manual: bool = False) -> None:
    payload = {"delivery_id": str(delivery.id), "attempt": delivery.attempts, "manual": manual}
    enqueue(session, "deliver_webhook", payload, run_after=delivery.next_attempt_at)


def list_deliveries(
    session: Session, organisation_id: uuid.UUID, cursor: uuid.UUID | None
) -> tuple[list[tuple[WebhookDelivery, str]], uuid.UUID | None]:
    """Deliveries with the endpoint's address, newest first. The cursor is the last id of the previous page."""
    position = tuple_(WebhookDelivery.created_at, WebhookDelivery.id)
    query = (
        select(WebhookDelivery, WebhookEndpoint.url)
        .join(WebhookEndpoint, WebhookEndpoint.id == WebhookDelivery.endpoint_id)
        .where(WebhookDelivery.organisation_id == organisation_id)
        .order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id.desc())
        .limit(PAGE_SIZE + 1)
    )
    if cursor is not None:
        last = session.scalar(
            select(WebhookDelivery).where(
                WebhookDelivery.id == cursor, WebhookDelivery.organisation_id == organisation_id
            )
        )
        if last is None:
            raise not_found()
        query = query.where(position < tuple_(last.created_at, last.id))
    rows = [(delivery, url) for delivery, url in session.execute(query)]
    page = rows[:PAGE_SIZE]
    return page, page[-1][0].id if len(rows) > PAGE_SIZE else None


# Delivery


def sign(secret: str, timestamp: str, body: bytes) -> str:
    return "v1=" + hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


@handler("deliver_webhook")
def deliver(session: Session, payload: dict[str, Any]) -> None:
    """One attempt. A failed attempt is a normal result: it plans the next one and lets this job finish.

    No database transaction is open during the call. What to send is read in a session of its own, closed before the
    call. The worker's session is first used after it, so the result, the next job and this job's completion commit
    together. A worker that dies in between repeats the attempt, with the same event id.
    """
    delivery_id, attempt = uuid.UUID(payload["delivery_id"]), int(payload["attempt"])
    with get_sessionmaker()() as reader:
        row = reader.execute(
            select(WebhookDelivery, WebhookEndpoint)
            .join(WebhookEndpoint, WebhookEndpoint.id == WebhookDelivery.endpoint_id)
            .where(WebhookDelivery.id == delivery_id)
        ).one_or_none()
        if row is None or not _is_current(row[0], attempt):
            return
        delivery, endpoint = row
        held_back = not payload["manual"] and _is_timing_out(reader, delivery)

    code: int | None = None
    error: str | None = None
    final = False
    secret = decrypt(_SECRET_PURPOSE, endpoint.secret_encrypted)
    if endpoint.disabled_at is not None:
        error, final = "webhook_disabled", True
    elif secret is None:
        error, final = "secret_unreadable", True
    elif held_back:
        error = "held_back"
    else:
        try:
            code = _send(endpoint.url, secret, delivery)
            error = None if 200 <= code < 300 else "bad_status"
        except safe_http.DeliveryError as failure:
            error = failure.code
    _record_attempt(session, delivery_id, attempt, code, error, final)


def _is_current(delivery: WebhookDelivery, attempt: int) -> bool:
    """False if this attempt was already made, by this job's earlier run or after a manual resend."""
    return delivery.status == "pending" and delivery.attempts == attempt


def _is_timing_out(session: Session, delivery: WebhookDelivery) -> bool:
    """Another delivery to this endpoint just timed out and waits for its retry.

    Then this one waits too. Otherwise one dead server and a large import would keep the workers waiting for hours,
    and matching runs on the same workers.
    """
    return bool(
        session.scalar(
            select(
                exists().where(
                    WebhookDelivery.endpoint_id == delivery.endpoint_id,
                    WebhookDelivery.id != delivery.id,
                    WebhookDelivery.status == "pending",
                    WebhookDelivery.last_error == "timeout",
                    WebhookDelivery.next_attempt_at > datetime.now(UTC),
                )
            )
        )
    )


def _send(url: str, secret: str, delivery: WebhookDelivery) -> int:
    body = json.dumps(delivery.payload, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    return safe_http.post(
        url,
        body,
        {
            "Content-Type": "application/json",
            "User-Agent": "Tahaqquq-Webhooks/1",
            "Tahaqquq-Event-Id": str(delivery.id),
            "Tahaqquq-Timestamp": timestamp,
            "Tahaqquq-Signature": sign(secret, timestamp, body),
        },
    )


def _record_attempt(
    session: Session, delivery_id: uuid.UUID, attempt: int, code: int | None, error: str | None, final: bool
) -> None:
    delivery = session.scalar(
        select(WebhookDelivery).where(WebhookDelivery.id == delivery_id).with_for_update()
    )
    if delivery is None or not _is_current(delivery, attempt):
        return
    now = datetime.now(UTC)
    delivery.attempts = attempt + 1
    delivery.response_code = code
    delivery.last_error = error
    delivery.next_attempt_at = None
    if error is None:
        delivery.status = "delivered"
        delivery.delivered_at = now
    elif final or attempt >= len(RETRY_DELAYS):
        delivery.status = "failed"
    else:
        delivery.next_attempt_at = now + RETRY_DELAYS[attempt]
        _enqueue(session, delivery)
    count_webhook("retry" if delivery.status == "pending" else delivery.status)
    logger.info(
        "webhook attempt",
        extra={"delivery_id": delivery.id, "status": delivery.status, "attempt": attempt + 1, "error": error},
    )
