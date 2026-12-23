"""Accounts and sessions.

Everything that changes a user's sessions or password first locks the user row. Without that, a token refreshed
at the same moment as a sign-out or a password reset would survive it.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.errors import AppError
from app.core.security import create_access_token, hash_token, new_token
from app.models import EmailToken, User, UserSession
from app.models.accounts import EmailTokenPurpose, Language
from app.services import demo, passwords
from app.services.email import send_email

logger = logging.getLogger(__name__)

# Counted from the sign-in. Refreshing does not extend it.
SESSION_LIFETIME = timedelta(days=30)
LINK_LIFETIME: dict[EmailTokenPurpose, timedelta] = {
    "verify_email": timedelta(hours=24),
    "reset_password": timedelta(hours=1),
}
# Two tabs can send the same refresh token at once. The later one is not treated as theft within this time.
ROTATION_GRACE = timedelta(seconds=10)


@dataclass(frozen=True)
class Tokens:
    access: str
    refresh: str | None  # None: the browser already has a newer one
    expires_at: datetime


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    body: str


# Accounts


def sign_up(session: Session, email: str, password: str, language: Language) -> Email:
    """Creates the account, or writes to its owner if it exists. The caller cannot tell which one happened."""
    password_hash = passwords.hash_password(password)
    user_id = session.scalar(
        insert(User)
        .values(email=email.lower(), password_hash=password_hash, language=language)
        .on_conflict_do_nothing()
        .returning(User.id)
    )
    if user_id is not None:
        message = _link_email(session, user_id, email, language, "verify_email", _VERIFY)
    else:
        # The password is not replaced, even if the address was never confirmed: someone else may have typed it.
        user = session.scalars(_by_email(email)).one()
        message = _link_email(session, user.id, user.email, user.language, "reset_password", _ACCOUNT_EXISTS)
    session.commit()
    return message


def verify_email(session: Session, token: str, password: str) -> None:
    """Needs the password as well as the link.

    Otherwise anyone could sign up with somebody else's address, and that person's click would activate an account
    whose password the stranger knows. The owner of the address can still take the account with a password reset.
    """
    user = _use_link(session, token, "verify_email")
    if not passwords.verify_password(user.password_hash, password):
        session.rollback()  # the link stays usable after a typing mistake
        raise AppError(401, "invalid_credentials", "The password is not the one chosen at sign-up.")
    user.email_verified_at = user.email_verified_at or datetime.now(UTC)
    session.commit()


def reset_password(session: Session, token: str, password: str) -> None:
    user = _use_link(session, token, "reset_password")
    now = datetime.now(UTC)
    user.password_hash = passwords.hash_password(password)
    # The link reached this address, which proves the same thing as the confirmation link.
    user.email_verified_at = user.email_verified_at or now
    session.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    session.execute(
        update(EmailToken)
        .where(EmailToken.user_id == user.id, EmailToken.used_at.is_(None), EmailToken.expires_at > now)
        .values(used_at=now)
    )
    session.commit()


def set_language(session: Session, user: User, language: Language) -> None:
    user.language = language
    session.commit()


# Emails


def deliver(message: Email) -> None:
    """For background tasks, where nothing above can handle the error. The user can ask for a new link."""
    try:
        send_email(message.to, message.subject, message.body)
    except Exception as error:
        # The error text can hold the address.
        logger.error("email not sent", extra={"error": type(error).__name__})


def send_link(email: str, purpose: EmailTokenPurpose) -> None:
    """Runs after the answer, so neither the answer nor its timing says whether the account exists."""
    with get_sessionmaker()() as session:
        user = session.scalar(_by_email(email))
        if user is None or (purpose == "verify_email" and user.email_verified_at):
            return
        texts = _VERIFY if purpose == "verify_email" else _RESET
        message = _link_email(session, user.id, user.email, user.language, purpose, texts)
        session.commit()
    deliver(message)


def _link_email(
    session: Session,
    user_id: uuid.UUID,
    email: str,
    language: Language,
    purpose: EmailTokenPurpose,
    texts: dict[Language, tuple[str, str]],
) -> Email:
    token = new_token()
    session.add(
        EmailToken(
            user_id=user_id,
            purpose=purpose,
            token_hash=hash_token(token),
            expires_at=datetime.now(UTC) + LINK_LIFETIME[purpose],
        )
    )
    page = "verify-email" if purpose == "verify_email" else "reset-password"
    # Browsers never send the part after #, so the token stays out of every server log.
    link = f"{get_settings().public_url.rstrip('/')}/{page}#{token}"
    subject, body = texts[language]
    return Email(email, subject, body.format(link=link))


def _use_link(session: Session, token: str, purpose: EmailTokenPurpose) -> User:
    token_hash = hash_token(token)
    user_id = session.scalar(select(EmailToken.user_id).where(EmailToken.token_hash == token_hash))
    user = _lock_user(session, user_id) if user_id else None
    now = datetime.now(UTC)
    used = session.scalar(
        update(EmailToken)
        .where(
            EmailToken.token_hash == token_hash,
            EmailToken.purpose == purpose,
            EmailToken.used_at.is_(None),
            EmailToken.expires_at > now,
        )
        .values(used_at=now)
        .returning(EmailToken.id)
    )
    if user is None or used is None:
        raise AppError(400, "link_invalid", "The link is wrong, expired or already used.")
    return user


# Sessions


def sign_in(session: Session, email: str, password: str) -> tuple[User, Tokens]:
    invalid = AppError(401, "invalid_credentials", "The email or the password is wrong.")
    found = session.scalar(_by_email(email))
    checked_hash = found.password_hash if found else None
    if not passwords.verify_password(checked_hash, password) or found is None:
        raise invalid
    user = _lock_user(session, found.id)
    if user is None or user.password_hash != checked_hash:  # reset while we were checking the old one
        raise invalid
    if user.email_verified_at is None:
        raise AppError(403, "email_not_verified", "Confirm the email address first.")
    if passwords.needs_rehash(user.password_hash):
        user.password_hash = passwords.hash_password(password)
    return user, _start_session(session, user)


def sign_in_to_demo(session: Session) -> tuple[User, Tokens]:
    """The route checks that this is the public demo."""
    user = _lock_user(session, demo.USER_ID)
    if user is None:
        raise AppError(503, "demo_not_ready", "The demo is being prepared. Try again in a minute.")
    return user, _start_session(session, user)


def _start_session(session: Session, user: User) -> Tokens:
    now = datetime.now(UTC)
    session.execute(delete(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at < now))
    tokens = _add_session(session, user.id, uuid.uuid4(), now + SESSION_LIFETIME)
    session.commit()
    return tokens


def refresh(session: Session, token: str) -> Tokens:
    ended = AppError(401, "unauthenticated", "The session has ended. Sign in again.")
    token_hash = hash_token(token)
    user_id = session.scalar(select(UserSession.user_id).where(UserSession.token_hash == token_hash))
    if user_id is None:
        raise ended
    _lock_user(session, user_id)
    current = session.scalar(select(UserSession).where(UserSession.token_hash == token_hash))
    now = datetime.now(UTC)
    if current is None or current.expires_at <= now:
        raise ended

    if current.revoked_at is None:
        current.revoked_at = now
        tokens = _add_session(session, user_id, current.family_id, current.expires_at)
        session.commit()
        return tokens

    family_is_active = session.scalar(
        select(UserSession.id)
        .where(UserSession.family_id == current.family_id, UserSession.revoked_at.is_(None))
        .limit(1)
    )
    if family_is_active and now - current.revoked_at <= ROTATION_GRACE:
        # Another tab was first and its answer carries the new refresh token. Handing out a second one would
        # let a stolen token live on unnoticed, so this answer only has a short access token.
        return Tokens(create_access_token(user_id, current.family_id), None, current.expires_at)
    if family_is_active:
        _revoke_family(session, current.family_id)
        session.commit()
        logger.warning(
            "refresh token reused, session revoked",
            extra={"user_id": str(user_id), "family_id": str(current.family_id)},
        )
    raise ended


def sign_out(session: Session, token: str) -> None:
    token_hash = hash_token(token)
    row = session.execute(
        select(UserSession.user_id, UserSession.family_id).where(UserSession.token_hash == token_hash)
    ).one_or_none()
    if row is None:
        return
    _lock_user(session, row.user_id)
    _revoke_family(session, row.family_id)
    session.commit()


def _add_session(session: Session, user_id: uuid.UUID, family_id: uuid.UUID, expires_at: datetime) -> Tokens:
    token = new_token()
    session.add(
        UserSession(user_id=user_id, family_id=family_id, token_hash=hash_token(token), expires_at=expires_at)
    )
    return Tokens(create_access_token(user_id, family_id), token, expires_at)


def _revoke_family(session: Session, family_id: uuid.UUID) -> None:
    session.execute(
        update(UserSession)
        .where(UserSession.family_id == family_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


def _by_email(email: str) -> Select[User]:
    return select(User).where(func.lower(User.email) == email.lower())


def _lock_user(session: Session, user_id: uuid.UUID) -> User | None:
    """The user as it is now. Does not block other tables from referring to the user."""
    return session.scalar(
        select(User).where(User.id == user_id).with_for_update(key_share=True),
        execution_options={"populate_existing": True},
    )


_VERIFY: dict[Language, tuple[str, str]] = {
    "en": (
        "Confirm your email for Tahaqquq",
        "Hello,\n\n"
        "Open this link to confirm your email address and finish creating your Tahaqquq account:\n\n{link}\n\n"
        "The link works once and expires after 24 hours.\n"
        "If you did not create an account, ignore this email and do not open the link.\n",
    ),
    "ar": (
        "أكّد بريدك الإلكتروني في تحقّق",
        "مرحبًا،\n\n"
        "افتح هذا الرابط لتأكيد بريدك الإلكتروني وإكمال إنشاء حسابك في تحقّق:\n\n{link}\n\n"
        "يعمل الرابط مرة واحدة وتنتهي صلاحيته بعد 24 ساعة.\n"
        "إذا لم تنشئ حسابًا، فتجاهل هذه الرسالة ولا تفتح الرابط.\n",
    ),
}
_RESET: dict[Language, tuple[str, str]] = {
    "en": (
        "Choose a new password for Tahaqquq",
        "Hello,\n\n"
        "Open this link to choose a new password for your Tahaqquq account:\n\n{link}\n\n"
        "The link works once and expires after one hour. Changing the password signs you out everywhere.\n"
        "If you did not ask for this, ignore this email. Your password stays the same.\n",
    ),
    "ar": (
        "اختر كلمة مرور جديدة في تحقّق",
        "مرحبًا،\n\n"
        "افتح هذا الرابط لاختيار كلمة مرور جديدة لحسابك في تحقّق:\n\n{link}\n\n"
        "يعمل الرابط مرة واحدة وتنتهي صلاحيته بعد ساعة. تغيير كلمة المرور يسجّل خروجك من كل الأجهزة.\n"
        "إذا لم تطلب ذلك، فتجاهل هذه الرسالة. كلمة مرورك لن تتغير.\n",
    ),
}
_ACCOUNT_EXISTS: dict[Language, tuple[str, str]] = {
    "en": (
        "You already have a Tahaqquq account",
        "Hello,\n\n"
        "Someone tried to create a Tahaqquq account with this email address, but it already has one.\n"
        "If it was you, sign in with your password, or open this link to choose a new one:\n\n{link}\n\n"
        "The link works once and expires after one hour.\n"
        "If it was not you, ignore this email. Nothing has changed.\n",
    ),
    "ar": (
        "لديك حساب في تحقّق من قبل",
        "مرحبًا،\n\n"
        "حاول أحدهم إنشاء حساب في تحقّق بهذا البريد الإلكتروني، لكنه مرتبط بحساب موجود.\n"
        "إذا كنت أنت، فسجّل الدخول بكلمة مرورك، أو افتح هذا الرابط لاختيار كلمة مرور جديدة:\n\n{link}\n\n"
        "يعمل الرابط مرة واحدة وتنتهي صلاحيته بعد ساعة.\n"
        "إذا لم تكن أنت، فتجاهل هذه الرسالة. لم يتغير شيء.\n",
    ),
}
