import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, not_found
from app.core.permissions import Permission
from app.core.security import hash_token, new_token
from app.models import Invitation, Membership, User
from app.models.accounts import Role
from app.services import audit
from app.services.email import send_email
from app.services.organisations import lock_for, lock_organisation, require_verified_email
from app.services.rate_limit import hit

logger = logging.getLogger(__name__)

LIFETIME = timedelta(days=7)

# The invited person has no saved language yet, so the email has both.
_SUBJECT = "Your Tahaqquq invitation | دعوتك إلى تحقّق"
_BODY = """\
You are invited to join "{name}" on Tahaqquq. Open this link to accept. It works once, for 7 days:
{link}

If you did not expect this, ignore this email.

----

أنت مدعوّ للانضمام إلى "{name}" على تحقّق. افتح هذا الرابط للقبول. يعمل مرة واحدة خلال 7 أيام:
{link}

إذا لم تكن تتوقع هذه الرسالة فتجاهلها.
"""


def list_pending(session: Session, organisation_id: uuid.UUID) -> Sequence[Invitation]:
    """Expired ones are included, so the owner sees that nobody answered."""
    return session.scalars(
        select(Invitation)
        .where(
            Invitation.organisation_id == organisation_id,
            Invitation.used_at.is_(None),
            Invitation.revoked_at.is_(None),
        )
        .order_by(Invitation.created_at.desc(), Invitation.id)
    ).all()


def create(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, email: str, role: Role
) -> Invitation:
    # Anyone can create an organisation, so without a limit this would be a way to send spam.
    hit(session, f"invitations:{actor_id}", 30, timedelta(days=1))
    organisation = lock_for(session, organisation_id, actor_id, Permission.MANAGE_MEMBERS)
    already_member = exists().where(
        Membership.organisation_id == organisation_id,
        Membership.user_id == User.id,
        func.lower(User.email) == email.lower(),
    )
    if session.scalar(select(already_member)):
        raise AppError(409, "already_member", "This person is already a member.")

    now = datetime.now(UTC)
    # Inviting the same address again sends a new link, and the old one stops working.
    for old in list_pending(session, organisation_id):
        if old.email.lower() == email.lower():
            old.revoked_at = now
    token = new_token()
    invitation = Invitation(
        id=uuid.uuid4(),
        organisation_id=organisation_id,
        email=email,
        role=role,
        token_hash=hash_token(token),
        invited_by=actor_id,
        expires_at=now + LIFETIME,
    )
    session.add(invitation)
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action="invitation.created",
        target_type="invitation",
        target_id=invitation.id,
        after={"role": role},
    )
    session.commit()

    # After the commit: a slow mail server must not hold the locks. A fragment never reaches a server log.
    link = f"{get_settings().public_url}/invitation#{token}"
    try:
        send_email(email, _SUBJECT, _BODY.format(name=organisation.name, link=link))
    except OSError as error:  # smtplib errors are OSErrors too
        logger.warning("invitation %s: email not sent (%s)", invitation.id, type(error).__name__)
        raise AppError(502, "email_not_sent", "The invitation email could not be sent.") from error
    return invitation


def revoke(
    session: Session, organisation_id: uuid.UUID, actor_id: uuid.UUID, invitation_id: uuid.UUID
) -> None:
    lock_for(session, organisation_id, actor_id, Permission.MANAGE_MEMBERS)
    invitation = session.scalar(
        select(Invitation).where(
            Invitation.id == invitation_id,
            Invitation.organisation_id == organisation_id,
            Invitation.used_at.is_(None),
            Invitation.revoked_at.is_(None),
        )
    )
    if invitation is None:
        raise not_found()
    invitation.revoked_at = datetime.now(UTC)
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action="invitation.revoked",
        target_type="invitation",
        target_id=invitation.id,
        before={"role": invitation.role},
    )
    session.commit()


def accept(session: Session, user: User, token: str) -> uuid.UUID:
    """Makes the user a member and returns the organisation's id."""
    invalid = AppError(404, "invitation_invalid", "The invitation was used, cancelled or has expired.")
    token_hash = hash_token(token)
    organisation_id = session.scalar(
        select(Invitation.organisation_id).where(Invitation.token_hash == token_hash)
    )
    if organisation_id is None:
        raise invalid
    # Always the organisation first, then its rows. The invitation is read again under the lock.
    lock_organisation(session, organisation_id)
    invitation = session.scalar(select(Invitation).where(Invitation.token_hash == token_hash))
    if invitation is None:
        raise invalid

    require_verified_email(user)
    if invitation.email.lower() != user.email.lower():
        raise AppError(403, "invitation_wrong_email", "The invitation is for another email address.")
    now = datetime.now(UTC)
    if invitation.used_at or invitation.revoked_at or invitation.expires_at <= now:
        raise invalid
    is_member = exists().where(Membership.organisation_id == organisation_id, Membership.user_id == user.id)
    if session.scalar(select(is_member)):
        raise AppError(409, "already_member", "You are already a member.")

    invitation.used_at = now
    session.add(Membership(organisation_id=organisation_id, user_id=user.id, role=invitation.role))
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=user.id,
        action="member.joined",
        target_type="member",
        target_id=user.id,
        after={"role": invitation.role, "invitation_id": str(invitation.id)},
    )
    session.commit()
    return organisation_id
