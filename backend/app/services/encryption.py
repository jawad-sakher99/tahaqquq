"""Encrypts the few secrets we must be able to read again. Every purpose has its own key, derived from SECRET_KEY."""

import base64

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings


def derive_key(purpose: str) -> bytes:
    hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=f"tahaqquq:{purpose}".encode())
    return hkdf.derive(get_settings().secret_key.get_secret_value().encode())


def _fernet(purpose: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(derive_key(purpose)))


def encrypt(purpose: str, text: str) -> str:
    return _fernet(purpose).encrypt(text.encode()).decode()


def decrypt(purpose: str, token: str) -> str | None:
    """None if the token is damaged or was made with another SECRET_KEY."""
    try:
        return _fernet(purpose).decrypt(token).decode()
    except InvalidToken:
        return None
