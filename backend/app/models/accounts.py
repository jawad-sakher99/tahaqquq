import uuid
from datetime import datetime
from typing import Literal, get_args

from sqlalchemy import ForeignKey, Index, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin, TenantMixin, one_of

Role = Literal["owner", "treasurer", "viewer"]
Language = Literal["en", "ar"]
EmailTokenPurpose = Literal["verify_email", "reset_password"]


class User(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        Index("uq_users_email_lower", func.lower(text("email")), unique=True),
        one_of("language", get_args(Language)),
    )

    email: Mapped[str]
    password_hash: Mapped[str]
    language: Mapped[Language] = mapped_column(Text, server_default="en")
    email_verified_at: Mapped[datetime | None]


class EmailToken(IdMixin, CreatedAtMixin, Base):
    """A one-time link sent by email. Only the hash is stored."""

    __tablename__ = "email_tokens"
    __table_args__ = (one_of("purpose", get_args(EmailTokenPurpose)),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[EmailTokenPurpose] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class UserSession(IdMixin, CreatedAtMixin, Base):
    """One refresh token. Rotation adds a row to the same family; using a revoked row revokes the family."""

    __tablename__ = "sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    family_id: Mapped[uuid.UUID] = mapped_column(index=True)
    token_hash: Mapped[str] = mapped_column(unique=True)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]


class RateLimit(Base):
    """Fixed-window counters, shared by every API process."""

    __tablename__ = "rate_limits"

    key: Mapped[str] = mapped_column(primary_key=True)
    window_start: Mapped[datetime] = mapped_column(primary_key=True, index=True)
    count: Mapped[int] = mapped_column(server_default="0")


class Organisation(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "organisations"

    name: Mapped[str]
    auto_confirm: Mapped[bool] = mapped_column(server_default=text("true"))


class Membership(IdMixin, CreatedAtMixin, TenantMixin, Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("organisation_id", "user_id"), one_of("role", get_args(Role)))

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[Role] = mapped_column(Text)


class Invitation(IdMixin, CreatedAtMixin, TenantMixin, Base):
    __tablename__ = "invitations"
    __table_args__ = (one_of("role", get_args(Role)),)

    email: Mapped[str]
    role: Mapped[Role] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(unique=True)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
