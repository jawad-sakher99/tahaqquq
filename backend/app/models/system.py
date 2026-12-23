import uuid
from datetime import datetime
from typing import Any, Literal, get_args

from sqlalchemy import BigInteger, ForeignKey, Identity, Index, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin, TenantMixin, one_of

JobStatus = Literal["queued", "running", "done", "dead"]
DeliveryStatus = Literal["pending", "delivered", "failed"]


class AuditEvent(IdMixin, Base):
    """Append-only. A trigger rejects UPDATE and DELETE, and each hash covers the previous one.

    There are no foreign keys, so the log survives a deleted user or organisation. It holds ids, never names.
    """

    __tablename__ = "audit_events"
    __table_args__ = (Index(None, "organisation_id", "position"),)

    position: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True)
    organisation_id: Mapped[uuid.UUID]
    actor_id: Mapped[uuid.UUID | None]
    action: Mapped[str]
    target_type: Mapped[str]
    target_id: Mapped[uuid.UUID | None]
    before: Mapped[dict[str, Any] | None]
    after: Mapped[dict[str, Any] | None]
    request_id: Mapped[str | None]
    # Set by the application, because the hash covers it.
    created_at: Mapped[datetime]
    previous_hash: Mapped[str]
    hash: Mapped[str]


class Job(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        one_of("status", get_args(JobStatus)),
        Index("ix_jobs_waiting", "run_after", postgresql_where=text("status IN ('queued', 'running')")),
    )

    type: Mapped[str]
    payload: Mapped[dict[str, Any]]
    status: Mapped[JobStatus] = mapped_column(Text, server_default="queued")
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    attempts: Mapped[int] = mapped_column(server_default="0")
    leased_until: Mapped[datetime | None]
    # Changes with every lease, so a worker that lost its lease cannot finish the job.
    lease_id: Mapped[uuid.UUID | None]
    last_error: Mapped[str | None]
    finished_at: Mapped[datetime | None]


class ApiKey(IdMixin, CreatedAtMixin, TenantMixin, Base):
    __tablename__ = "api_keys"

    name: Mapped[str]
    prefix: Mapped[str] = mapped_column(unique=True)
    key_hash: Mapped[str]
    scopes: Mapped[list[str]]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    last_used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]


class IdempotencyKey(IdMixin, CreatedAtMixin, TenantMixin, Base):
    """The first answer to an API call, returned again if the caller repeats it."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("api_key_id", "key"),)

    api_key_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("api_keys.id", ondelete="CASCADE"))
    key: Mapped[str]
    request_hash: Mapped[str]
    response: Mapped[dict[str, Any] | None]


class WebhookEndpoint(IdMixin, CreatedAtMixin, TenantMixin, Base):
    __tablename__ = "webhook_endpoints"

    url: Mapped[str]
    secret_encrypted: Mapped[str]
    events: Mapped[list[str]]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    disabled_at: Mapped[datetime | None]


class WebhookDelivery(IdMixin, CreatedAtMixin, TenantMixin, Base):
    __tablename__ = "webhook_deliveries"
    __table_args__ = (one_of("status", get_args(DeliveryStatus)),)

    endpoint_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("webhook_endpoints.id", ondelete="CASCADE"), index=True
    )
    event: Mapped[str]
    payload: Mapped[dict[str, Any]]
    status: Mapped[DeliveryStatus] = mapped_column(Text, server_default="pending")
    attempts: Mapped[int] = mapped_column(server_default="0")
    response_code: Mapped[int | None]
    last_error: Mapped[str | None]
    next_attempt_at: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
