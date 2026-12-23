"""The public live demo: one shared account, one synthetic organisation, rebuilt every night.

Everything here does nothing or answers 404 unless DEMO_MODE is on. Use a database of its own for the demo.
"""

import logging
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import delete, exists, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, not_found
from app.core.security import new_token
from app.importing.values import AMMAN
from app.jobs.queue import enqueue, handler
from app.models import Collection, Job, Membership, Organisation, PaymentRequest, User
from app.services import audit, passwords
from app.services.sample_data import create_sample_data, day_before, first_transfer

logger = logging.getLogger(__name__)

RESET_JOB = "reset_demo"
# Fixed, so that the reset can never delete anything else.
ORGANISATION_ID = uuid.UUID("de300000-0000-4000-8000-000000000001")
USER_ID = uuid.UUID("de300000-0000-4000-8000-000000000002")

# Every other request that changes something is refused, so a new feature stays closed until someone adds it here.
# What is missing on purpose, because one public account is shared by strangers:
# - Sign-up, password sign-in, resets and invitations: they take real addresses and send emails.
# - New or edited collections: an alias on a public payment page could collect real money.
# - New, imported or edited payers, and refund notes: strangers would see real personal data typed there.
# - API keys and webhooks: they would let anyone automate this server or make it call other addresses.
# - New organisations: the nightly reset would not remove them.
# - Settings, members, deleting personal data or the organisation: one visitor would break the demo for the others.
ALLOWED_WRITES = {
    ("POST", "/api/auth/demo"),
    ("POST", "/api/auth/refresh"),
    ("POST", "/api/auth/sign-out"),
    ("PATCH", "/api/auth/me"),  # the language only
    ("POST", "/api/organisations/{organisation_id}/collections/{collection_id}/open"),
    ("POST", "/api/organisations/{organisation_id}/collections/{collection_id}/close"),
    ("POST", "/api/organisations/{organisation_id}/payment-requests/{request_id}/cancel"),
    ("POST", "/api/organisations/{organisation_id}/payment-requests/{request_id}/new-link"),
    # The upload itself accepts the sample statements only.
    ("POST", "/api/organisations/{organisation_id}/imports"),
    ("POST", "/api/organisations/{organisation_id}/imports/{import_id}/preview"),
    ("POST", "/api/organisations/{organisation_id}/imports/{import_id}/start"),
    ("POST", "/api/organisations/{organisation_id}/imports/{import_id}/cancel"),
    ("POST", "/api/organisations/{organisation_id}/review/{transaction_id}/confirm"),
    ("POST", "/api/organisations/{organisation_id}/review/{transaction_id}/reject"),
    ("POST", "/api/organisations/{organisation_id}/review/{transaction_id}/dismiss"),
    ("POST", "/api/organisations/{organisation_id}/review/{transaction_id}/restore"),
    ("POST", "/api/organisations/{organisation_id}/allocations/{allocation_id}/reverse"),
    ("POST", "/api/public/payments/{token}/claim"),
}


def demo_disabled() -> AppError:
    return AppError(403, "demo_disabled", "This is switched off in the public demo.")


def schedule_reset(session: Session) -> None:
    """Queues the first reset. Each reset queues the next one, also if a free host slept through midnight."""
    if not get_settings().demo_mode:
        return
    waiting = exists().where(Job.type == RESET_JOB, Job.status.in_(("queued", "running")))
    if not session.scalar(select(waiting)):
        enqueue(session, RESET_JOB, {})


@handler(RESET_JOB)
def reset_demo(session: Session, _: dict[str, Any]) -> None:
    """Visitors stay signed in, because the account and the organisation's id stay the same."""
    if not get_settings().demo_mode:
        return
    deleted = session.scalar(
        delete(Organisation).where(Organisation.id == ORGANISATION_ID).returning(Organisation.id)
    )
    if deleted:
        _audit(session, "organisation.deleted")
    if session.get(User, USER_ID) is None:
        session.add(
            User(
                id=USER_ID,
                email="demo@example.com",
                password_hash=passwords.hash_password(new_token()),  # nobody knows it
                email_verified_at=datetime.now(UTC),
            )
        )
    session.add(Organisation(id=ORGANISATION_ID, name="Sample student club / نادٍ تجريبي", auto_confirm=True))
    session.flush()
    # Not an owner: the role itself then hides and refuses members, settings and integrations.
    session.add(Membership(organisation_id=ORGANISATION_ID, user_id=USER_ID, role="treasurer"))
    _audit(session, "organisation.created", {"auto_confirm": True})
    create_sample_data(session, ORGANISATION_ID, USER_ID)

    tomorrow = datetime.now(AMMAN).date() + timedelta(days=1)
    enqueue(session, RESET_JOB, {}, run_after=datetime.combine(tomorrow, time(), AMMAN))
    logger.info("demo reset")


def _audit(session: Session, action: str, after: dict[str, Any] | None = None) -> None:
    audit.record(
        session,
        organisation_id=ORGANISATION_ID,
        actor_id=None,
        action=action,
        target_type="organisation",
        target_id=ORGANISATION_ID,
        after=after,
    )


def sample_statements(session: Session) -> dict[str, str]:
    """The files a visitor can import, by name. They hold the reference codes of today's payers."""
    if not get_settings().demo_mode:
        raise not_found()
    created_at = session.scalar(
        select(Collection.created_at).where(Collection.organisation_id == ORGANISATION_ID).limit(1)
    )
    if created_at is None:
        return {}
    codes = dict(
        session.execute(
            select(PaymentRequest.payer_name, PaymentRequest.reference).where(
                PaymentRequest.organisation_id == ORGANISATION_ID
            )
        )
        .tuples()
        .all()
    )
    today = created_at.astimezone(AMMAN).date()
    return {"english": _english(codes, today), "arabic": _arabic(codes, today)}


def check_statement(session: Session, content: bytes) -> None:
    """Compares the whole file, so a real bank statement is refused before anything is stored."""
    if content not in [text.encode() for text in sample_statements(session).values()]:
        raise demo_disabled()


def _english(codes: dict[str, str], today: date) -> str:
    day = day_before(today, 1)
    return "\n".join(
        [
            "Date,Description,Sender,Amount,Reference",
            first_transfer(codes, today),
            f"{day},Workshop {codes['Tala Mockford']},TALA MOCKFORD,25.000,SAMPLE-2001",
            # Typed by hand, in small letters and with a space. It is still the same code.
            f"{day},tq {codes['Noor Fakeworth'][3:].lower()},NOOR FAKEWORTH,15.000,SAMPLE-2002",
            f"{day},Fee for the workshop,SAMI EXAMPLESON,15.000,SAMPLE-2003",
            f"{day},Lunch,Omar Pretender,3.250,SAMPLE-2004",
        ]
    )


def _arabic(codes: dict[str, str], today: date) -> str:
    """Money in and money out in two columns, with Arabic digits."""
    digits = str.maketrans("0123456789-", "٠١٢٣٤٥٦٧٨٩/")
    day = day_before(today, 1).translate(digits)
    return "\n".join(
        [
            "التاريخ,البيان,اسم المرسل,دائن,مدين,رقم المرجع",
            f"{day},رسوم الورشة {codes['هالة افتراضي']},هالة افتراضي,١٥٫٠٠٠,,SAMPLE-3001",
            f"{day},{codes['يزن وهمي']} دفعة أولى,يزن وهمي,٢٠٫٠٠٠,,SAMPLE-3002",
            f"{day},رسوم الورشة,رنا خيالي,٢٥٫٠٠٠,,SAMPLE-3003",
            f"{day},طباعة ملصقات,مطبعة تجريبية,,٨٫٠٠٠,SAMPLE-3004",
        ]
    )
