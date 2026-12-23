import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, get_args

from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin, TenantMixin, one_of

Rule = Literal["M1", "M2", "M3", "M4", "M5", "M6", "M7"]
# rejected is remembered: the pair is never suggested again. superseded: newer matching replaced it.
SuggestionStatus = Literal["open", "accepted", "rejected", "superseded"]
AllocationSource = Literal["auto", "manual"]


class MatchSuggestion(IdMixin, CreatedAtMixin, TenantMixin, Base):
    """One transaction-request pair. A ready split (M3) is several rows of the same transaction."""

    __tablename__ = "match_suggestions"
    __table_args__ = (
        one_of("rule", get_args(Rule)),
        one_of("status", get_args(SuggestionStatus)),
        CheckConstraint("amount > 0", name="amount"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score"),
        Index(
            "uq_match_suggestions_open_pair",
            "transaction_id",
            "request_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
    )

    transaction_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transactions.id", ondelete="CASCADE"))
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payment_requests.id", ondelete="CASCADE"), index=True
    )
    rule: Mapped[Rule] = mapped_column(Text)
    # What to allocate to this request if the suggestion is accepted.
    amount: Mapped[Decimal]
    score: Mapped[int]
    # Each reason is {"code": ..., plus values}. The web app turns it into a sentence.
    reasons: Mapped[list[dict[str, Any]]]
    engine_version: Mapped[str]
    status: Mapped[SuggestionStatus] = mapped_column(Text, server_default="open")


class Allocation(IdMixin, CreatedAtMixin, TenantMixin, Base):
    """Money of one transaction given to one request. Undo sets reversed_at; rows are never deleted.

    The trigger check_allocation keeps the active allocations of a transaction within its amount.
    """

    __tablename__ = "allocations"
    __table_args__ = (
        one_of("source", get_args(AllocationSource)),
        CheckConstraint("amount > 0", name="amount"),
    )

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), index=True
    )
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payment_requests.id", ondelete="CASCADE"), index=True
    )
    amount: Mapped[Decimal]
    source: Mapped[AllocationSource] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reversed_at: Mapped[datetime | None]
    reversed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RefundRecord(IdMixin, CreatedAtMixin, TenantMixin, Base):
    """Records that the organiser returned money outside Tahaqquq. Tahaqquq never moves money."""

    __tablename__ = "refund_records"
    __table_args__ = (CheckConstraint("amount > 0", name="amount"),)

    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payment_requests.id", ondelete="CASCADE"), index=True
    )
    amount: Mapped[Decimal]
    note: Mapped[str] = mapped_column(server_default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
