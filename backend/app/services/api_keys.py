"""Keys for other systems. A key is tq_<prefix>_<secret>: the prefix finds the row, and only a hash is stored."""

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core.errors import AppError, not_found
from app.core.permissions import Permission
from app.core.security import hash_token, new_token
from app.models import ApiKey
from app.services import audit, rate_limit
from app.services.organisations import lock_for

Scope = Literal["payment_requests:write", "payment_requests:read"]

MAX_ACTIVE_KEYS = 20
REQUESTS_PER_MINUTE = 120
BAD_KEYS_PER_MINUTE = 20

_MINUTE = timedelta(minutes=1)
_NO_KEY_HASH = hash_token("")


def create(
    session: Session, *, organisation_id: uuid.UUID, actor_id: uuid.UUID, name: str, scopes: list[Scope]
) -> tuple[ApiKey, str]:
    """The string is the whole key. It cannot be read again."""
    lock_for(session, organisation_id, actor_id, Permission.MANAGE_INTEGRATIONS)
    active = select(ApiKey.id).where(ApiKey.organisation_id == organisation_id, ApiKey.revoked_at.is_(None))
    if len(session.scalars(active).all()) >= MAX_ACTIVE_KEYS:
        raise AppError(409, "api_key_limit", "Revoke a key you no longer use first.")
    prefix = secrets.token_hex(6)
    secret = f"tq_{prefix}_{new_token()}"
    key = ApiKey(
        id=uuid.uuid4(),
        organisation_id=organisation_id,
        name=name,
        prefix=prefix,
        key_hash=hash_token(secret),
        scopes=sorted(set(scopes)),
        created_by=actor_id,
    )
    session.add(key)
    audit.record(
        session,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action="api_key.created",
        target_type="api_key",
        target_id=key.id,
        after={"prefix": prefix, "scopes": " ".join(key.scopes)},
    )
    session.commit()
    return key, secret


def list_keys(session: Session, organisation_id: uuid.UUID) -> list[ApiKey]:
    return list(
        session.scalars(
            select(ApiKey)
            .where(ApiKey.organisation_id == organisation_id)
            .order_by(ApiKey.created_at.desc(), ApiKey.id)
        )
    )


def revoke(session: Session, *, organisation_id: uuid.UUID, actor_id: uuid.UUID, key_id: uuid.UUID) -> None:
    lock_for(session, organisation_id, actor_id, Permission.MANAGE_INTEGRATIONS)
    key = session.scalar(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.organisation_id == organisation_id).with_for_update()
    )
    if key is None:
        raise not_found()
    if key.revoked_at is None:
        key.revoked_at = datetime.now(UTC)
        audit.record(
            session,
            organisation_id=organisation_id,
            actor_id=actor_id,
            action="api_key.revoked",
            target_type="api_key",
            target_id=key.id,
            after={"prefix": key.prefix},
        )
    session.commit()


def authenticate(session: Session, token: str, ip: str) -> ApiKey:
    """The active key for this token. Every wrong token gets the same answer and counts against its address."""
    parts = token.split("_", 2)
    prefix = parts[1] if len(parts) == 3 and parts[0] == "tq" and parts[1].isalnum() else ""
    key = session.scalar(select(ApiKey).where(ApiKey.prefix == prefix, ApiKey.revoked_at.is_(None)))
    # Compared even without a row, so the time does not tell whether a prefix exists.
    same = secrets.compare_digest(hash_token(token), key.key_hash if key else _NO_KEY_HASH)
    if key is None or not same:
        rate_limit.hit(session, f"api-key-bad:{ip}", BAD_KEYS_PER_MINUTE, _MINUTE)
        raise AppError(
            401,
            "invalid_api_key",
            "The API key is missing or not valid.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    rate_limit.hit(session, f"api-key:{key.id}", REQUESTS_PER_MINUTE, _MINUTE)
    now = datetime.now(UTC)
    session.execute(
        update(ApiKey)
        .where(ApiKey.id == key.id, or_(ApiKey.last_used_at.is_(None), ApiKey.last_used_at < now - _MINUTE))
        .values(last_used_at=now)
        .execution_options(synchronize_session=False)
    )
    # Committed now, so parallel calls with one key do not wait for each other on this row.
    session.commit()
    return key
