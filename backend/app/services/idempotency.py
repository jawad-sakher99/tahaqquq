"""An API call repeated with the same Idempotency-Key gets the first answer and changes nothing."""

import hashlib
import hmac
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import ApiKey, IdempotencyKey
from app.services.encryption import derive_key


def _fingerprint(request: dict[str, Any]) -> str:
    """Keyed: a plain hash of a name and phone number could be reversed by trying them all."""
    text = json.dumps(request, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hmac.new(derive_key("idempotency"), text.encode(), hashlib.sha256).hexdigest()


def claim(
    session: Session, api_key: ApiKey, key: str, request: dict[str, Any]
) -> tuple[IdempotencyKey, bool]:
    """(row, True) for the first call, which sets `response` before it commits. (row, False) for a repeat.

    A second call at the same moment waits at the insert until the first one commits or rolls back.
    """
    fingerprint = _fingerprint(request)
    new_id = session.scalar(
        insert(IdempotencyKey)
        .values(
            id=uuid.uuid4(),
            organisation_id=api_key.organisation_id,
            api_key_id=api_key.id,
            key=key,
            request_hash=fingerprint,
        )
        .on_conflict_do_nothing(index_elements=["api_key_id", "key"])
        .returning(IdempotencyKey.id)
    )
    row = session.scalars(
        select(IdempotencyKey).where(
            IdempotencyKey.organisation_id == api_key.organisation_id,
            IdempotencyKey.api_key_id == api_key.id,
            IdempotencyKey.key == key,
        )
    ).one()
    if new_id is None and not hmac.compare_digest(row.request_hash, fingerprint):
        raise AppError(
            422, "idempotency_key_reused", "This Idempotency-Key was already used with a different request."
        )
    return row, new_id is not None
