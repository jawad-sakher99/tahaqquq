"""Tokens. Random ones are stored as a hash only; the access token is a short-lived signed JWT."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import get_settings

ACCESS_COOKIE = "tq_access"
REFRESH_COOKIE = "tq_refresh"
CSRF_COOKIE = "tq_csrf"
CSRF_HEADER = "x-csrf-token"

ACCESS_TOKEN_LIFETIME = timedelta(minutes=10)


def new_token() -> str:
    """256 random bits, safe in a URL."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """A fast hash is enough here: the input is random, not a password."""
    return hashlib.sha256(token.encode()).hexdigest()


def create_access_token(user_id: uuid.UUID, family_id: uuid.UUID) -> str:
    claims = {"sub": str(user_id), "fam": str(family_id), "exp": datetime.now(UTC) + ACCESS_TOKEN_LIFETIME}
    return jwt.encode(claims, get_settings().secret_key.get_secret_value(), algorithm="HS256")


def read_access_token(token: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """(user_id, family_id), or None if the token is invalid or expired."""
    try:
        claims = jwt.decode(
            token,
            get_settings().secret_key.get_secret_value(),
            algorithms=["HS256"],
            options={"require": ["exp", "sub", "fam"]},
        )
        return uuid.UUID(claims["sub"]), uuid.UUID(claims["fam"])
    except (jwt.InvalidTokenError, ValueError):
        return None
