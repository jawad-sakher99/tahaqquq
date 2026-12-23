import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, get_args

from sqlalchemy import CheckConstraint, ForeignKey, LargeBinary, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin, TenantMixin, one_of

# uploaded: waiting for the mapping or the user's confirmation. queued and running: the worker has it.
ImportStatus = Literal["uploaded", "queued", "running", "done", "failed", "cancelled"]
Direction = Literal["in", "out"]


class LayoutProfile(IdMixin, CreatedAtMixin, TenantMixin, Base):
    """The column mapping for one statement layout, recognised next time by its header row."""

    __tablename__ = "layout_profiles"
    __table_args__ = (UniqueConstraint("organisation_id", "header_signature"),)

    name: Mapped[str]
    header_signature: Mapped[str]
    mapping: Mapped[dict[str, Any]]


class StatementImport(IdMixin, CreatedAtMixin, TenantMixin, Base):
    __tablename__ = "statement_imports"
    __table_args__ = (one_of("status", get_args(ImportStatus)),)

    layout_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("layout_profiles.id", ondelete="SET NULL")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    file_sha256: Mapped[str]
    # The uploaded file, only until the import finishes or is cancelled.
    content: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    mapping: Mapped[dict[str, Any] | None]
    status: Mapped[ImportStatus] = mapped_column(Text, server_default="uploaded")
    total_rows: Mapped[int] = mapped_column(server_default="0")
    imported_rows: Mapped[int] = mapped_column(server_default="0")
    duplicate_rows: Mapped[int] = mapped_column(server_default="0")
    bad_rows: Mapped[int] = mapped_column(server_default="0")
    # Stable error code, translated by the web app.
    error: Mapped[str | None]
    finished_at: Mapped[datetime | None]


class Transaction(IdMixin, CreatedAtMixin, TenantMixin, Base):
    """One bank row. A database trigger rejects changes to what the bank said."""

    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("organisation_id", "fingerprint"),
        CheckConstraint("amount > 0", name="amount"),
        one_of("direction", get_args(Direction)),
    )

    import_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("statement_imports.id", ondelete="CASCADE"), index=True
    )
    booked_at: Mapped[datetime]
    amount: Mapped[Decimal]
    direction: Mapped[Direction] = mapped_column(Text)
    sender_name: Mapped[str] = mapped_column(server_default="")
    note: Mapped[str] = mapped_column(server_default="")
    bank_reference: Mapped[str | None]
    fingerprint: Mapped[str]
    # A person decided that this money has nothing to do with any collection.
    dismissed_at: Mapped[datetime | None]
    dismissed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
