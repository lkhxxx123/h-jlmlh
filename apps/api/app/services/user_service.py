# app/services/user_service.py
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, verify_password
from app.models.user import User


class EmailTakenError(Exception): ...
class AuthError(Exception): ...
class UserNotFound(Exception): ...


class UserService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def register(self, *, email: str, password: str, display_name: str | None = None) -> User:
        existing = await self._s.scalar(select(User).where(User.email == email))
        if existing is not None:
            raise EmailTakenError(email)
        user = User(
            email=email,
            password_hash=hash_password(password),
            display_name=display_name or email.split("@")[0],
        )
        self._s.add(user)
        await self._s.commit()
        await self._s.refresh(user)
        return user

    async def authenticate(self, *, email: str, password: str) -> User:
        user = await self._s.scalar(select(User).where(User.email == email))
        if user is None or not verify_password(password, user.password_hash):
            raise AuthError("invalid credentials")
        return user

    async def get_by_id(self, user_id: str) -> User:
        # Coerce to UUID for sqlite compatibility (UUID(as_uuid=True) column).
        pk = UUID(user_id) if not isinstance(user_id, UUID) else user_id
        user = await self._s.get(User, pk)
        if user is None:
            raise UserNotFound(user_id)
        return user


# ----- env→DB startup seed: default admin account -----

async def seed_admin_from_env(
    session: AsyncSession,
    admin_email: str,
    admin_password: str,
) -> dict | None:
    """Idempotent: only creates an admin when the users table is empty AND
    both ADMIN_EMAIL and ADMIN_PASSWORD are configured. Returns a dict with
    the created admin's email/id so the caller can log it; returns None when
    skipped (already-seeded, or env incomplete).

    Re-running on every boot is safe — if any user exists we no-op. The
    `is_admin=True` flag is set explicitly here because `register()` doesn't
    accept it (public registration is intentionally non-admin). Password
    length is bounded the same way as `RegisterRequest` so a too-short env
    password fails fast with a log warning instead of producing an unusable
    account.
    """
    if not admin_email or not admin_password:
        return None
    if len(admin_password) < 8:
        import logging
        logging.getLogger(__name__).warning(
            "admin seed skipped: ADMIN_PASSWORD too short (need >= 8 chars)"
        )
        return None

    existing_id = await session.scalar(select(User.id).limit(1))
    if existing_id is not None:
        return None

    user = User(
        email=admin_email,
        password_hash=hash_password(admin_password),
        display_name=admin_email.split("@")[0],
        is_admin=True,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return {"email": user.email, "id": str(user.id)}
