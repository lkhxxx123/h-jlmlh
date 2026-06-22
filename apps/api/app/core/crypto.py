"""Symmetric encryption helpers for admin-managed secrets.

Uses Fernet (AES-128-CBC + HMAC-SHA256) with a key derived from
settings.secret_key via PBKDF2. Same `secret_key` used elsewhere (JWT
signing) so ops only manages one secret per environment.

Stored format: base64 URL-safe ciphertext. Plaintext is never written
to DB or logs — `redact_sensitive()` in app.core.logging scrubs it from
log records before they hit stdout."""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


def _fernet() -> Fernet:
    """Derive a stable Fernet key from the app's secret_key.

    PBKDF2-HMAC-SHA256 with a fixed (but unique per deployment) salt.
    Output is 32 url-safe base64 bytes as Fernet expects.
    """
    salt = b"jlmlh-agent-fernet-v1"  # constant — uniqueness comes from secret_key
    raw = hashlib.pbkdf2_hmac("sha256", settings.jwt_secret.encode(), salt, 100_000, dklen=32)
    return Fernet(base64.urlsafe_b64encode(raw))


def encrypt(plaintext: str | None) -> str | None:
    """Encrypt a string for DB storage. Returns None if input is None or empty."""
    if not plaintext:
        return None
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str | None) -> str | None:
    """Decrypt a Fernet ciphertext. Returns None if input is None or invalid."""
    if not ciphertext:
        return None
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken:
        return None
