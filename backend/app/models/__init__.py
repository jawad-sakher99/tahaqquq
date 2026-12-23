"""Import every model here, so Alembic and the test clean-up see its table."""

from app.models.accounts import (
    EmailToken,
    Invitation,
    Membership,
    Organisation,
    RateLimit,
    User,
    UserSession,
)
from app.models.bank import LayoutProfile, StatementImport, Transaction
from app.models.base import Base
from app.models.collections import Collection, PaymentRequest, PriceOption
from app.models.matching import Allocation, MatchSuggestion, RefundRecord
from app.models.system import ApiKey, AuditEvent, IdempotencyKey, Job, WebhookDelivery, WebhookEndpoint

__all__ = [
    "Allocation",
    "ApiKey",
    "AuditEvent",
    "Base",
    "Collection",
    "EmailToken",
    "IdempotencyKey",
    "Invitation",
    "Job",
    "LayoutProfile",
    "MatchSuggestion",
    "Membership",
    "Organisation",
    "PaymentRequest",
    "PriceOption",
    "RateLimit",
    "RefundRecord",
    "StatementImport",
    "Transaction",
    "User",
    "UserSession",
    "WebhookDelivery",
    "WebhookEndpoint",
]
