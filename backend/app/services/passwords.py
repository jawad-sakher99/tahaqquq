"""Argon2id with the library's defaults (RFC 9106, 64 MiB)."""

import threading

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.security import new_token

_hasher = PasswordHasher()
# Every hash takes 64 MiB, so a burst of sign-ins waits here instead of using up the memory.
_slots = threading.BoundedSemaphore(2)
_UNKNOWN_USER_HASH = _hasher.hash(new_token())


def hash_password(password: str) -> str:
    with _slots:
        return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Pass None for an unknown user: it takes as long as a wrong password and is always False."""
    with _slots:
        try:
            _hasher.verify(password_hash or _UNKNOWN_USER_HASH, password)
        except VerifyMismatchError:
            return False
    return password_hash is not None


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)
