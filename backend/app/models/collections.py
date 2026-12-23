import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal, get_args

from sqlalchemy import CheckConstraint, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin, TenantMixin, one_of

CollectionStatus = Literal["draft", "open", "closed"]


class Collection(IdMixin, CreatedAtMixin, TenantMixin, Base):
    __tablename__ = "collections"
    __table_args__ = (
        one_of("status", get_args(CollectionStatus)),
        CheckConstraint("closes_at IS NULL OR opens_at IS NULL OR closes_at > opens_at", name="dates"),
    )

    title: Mapped[str]
    cliq_alias: Mapped[str]
    status: Mapped[CollectionStatus] = mapped_column(Text, server_default="draft")
    opens_at: Mapped[datetime | None]
    closes_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Set when the owner permanently deleted the payers' names, phones and emails.
    personal_data_deleted_at: Mapped[datetime | None]


class PriceOption(IdMixin, CreatedAtMixin, TenantMixin, Base):
    __tablename__ = "price_options"
    __table_args__ = (CheckConstraint("amount > 0", name="amount"),)

    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), index=True
    )
    label: Mapped[str]
    amount: Mapped[Decimal]


class PaymentRequest(IdMixin, CreatedAtMixin, TenantMixin, Base):
    """What one payer is expected to pay. Its status is calculated from allocations and refunds, never stored."""

    __tablename__ = "payment_requests"
    __table_args__ = (
        UniqueConstraint("organisation_id", "reference"),
        CheckConstraint("amount_due > 0", name="amount_due"),
    )

    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), index=True
    )
    price_option_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("price_options.id", ondelete="SET NULL")
    )
    payer_name: Mapped[str]
    phone: Mapped[str | None]
    email: Mapped[str | None]
    amount_due: Mapped[Decimal]
    reference: Mapped[str]
    page_token_hash: Mapped[str] = mapped_column(unique=True)
    claimed_at: Mapped[datetime | None]
    cancelled_at: Mapped[datetime | None]
