"""Deletes rows nobody needs any more. Every worker calls this once a day."""

import logging
from datetime import timedelta

from sqlalchemy import delete, func, select

from app.core.db import get_sessionmaker
from app.models import EmailToken, IdempotencyKey, Job, RateLimit, WebhookDelivery
from app.services.demo import schedule_reset
from app.services.retention import empty_unneeded_texts

logger = logging.getLogger(__name__)

KEEP_DONE_JOBS = timedelta(days=7)
# Longer than any rate limit window.
KEEP_RATE_LIMITS = timedelta(days=2)
# Both are promised in docs/INTEGRATION.md.
KEEP_DELIVERIES = timedelta(days=90)
KEEP_IDEMPOTENCY_KEYS = timedelta(days=30)


def clean_up() -> None:
    """Dead jobs stay until an operator has looked at them."""
    with get_sessionmaker().begin() as session:
        # Workers that start together would otherwise wait for each other's deletes.
        if not session.scalar(select(func.pg_try_advisory_xact_lock(func.hashtextextended("clean-up", 0)))):
            return
        session.execute(
            delete(Job).where(Job.status == "done", Job.finished_at < func.now() - KEEP_DONE_JOBS)
        )
        session.execute(delete(RateLimit).where(RateLimit.window_start < func.now() - KEEP_RATE_LIMITS))
        session.execute(delete(EmailToken).where(EmailToken.expires_at < func.now()))
        session.execute(
            delete(WebhookDelivery).where(
                WebhookDelivery.created_at < func.now() - KEEP_DELIVERIES,
                # An old one that somebody just sent again still has an attempt ahead.
                func.coalesce(WebhookDelivery.next_attempt_at, WebhookDelivery.created_at)
                < func.now() - KEEP_DELIVERIES,
            )
        )
        session.execute(
            delete(IdempotencyKey).where(IdempotencyKey.created_at < func.now() - KEEP_IDEMPOTENCY_KEYS)
        )
        empty_unneeded_texts(session)
        schedule_reset(session)
    logger.info("clean-up done")
