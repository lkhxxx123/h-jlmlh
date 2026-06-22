from datetime import datetime, timedelta, timezone
from secrets import token_hex
from typing import Any
import jwt
from passlib.context import CryptContext
from app.core.config import settings

_pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(plain: str) -> str:
    return _pwd.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return _pwd.verify(plain, hashed)


def _create_token(payload: dict[str, Any], expires_delta: timedelta, token_type: str) -> str:
    now = datetime.now(timezone.utc)
    data = {
        **payload,
        "type": token_type,
        "iat": now,
        "exp": now + expires_delta,
        "jti": token_hex(16),
    }
    return jwt.encode(data, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_access_token(payload: dict[str, Any]) -> str:
    return _create_token(payload, timedelta(minutes=settings.access_token_expire_minutes), "access")


def create_refresh_token(payload: dict[str, Any]) -> str:
    return _create_token(payload, timedelta(days=settings.refresh_token_expire_days), "refresh")


def decode_token(token: str) -> dict[str, Any]:
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
