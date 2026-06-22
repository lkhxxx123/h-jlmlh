# tests/unit/test_user_service.py
import pytest
from app.services.user_service import UserService, EmailTakenError, AuthError

# NOTE: pytest_asyncio is configured with asyncio_mode=auto in pyproject.toml,
# so async test functions are auto-collected. Fixtures need explicit decorator.


async def test_register_creates_user(db_session):
    svc = UserService(db_session)
    user = await svc.register(email="a@b.com", password="password123")
    assert user.email == "a@b.com"
    assert user.password_hash != "password123"


async def test_register_duplicate_raises(db_session):
    svc = UserService(db_session)
    await svc.register(email="a@b.com", password="password123")
    with pytest.raises(EmailTakenError):
        await svc.register(email="a@b.com", password="other-pass")


async def test_authenticate_success(db_session):
    svc = UserService(db_session)
    await svc.register(email="a@b.com", password="password123")
    user = await svc.authenticate(email="a@b.com", password="password123")
    assert user is not None
    assert user.email == "a@b.com"


async def test_authenticate_wrong_password(db_session):
    svc = UserService(db_session)
    await svc.register(email="a@b.com", password="password123")
    with pytest.raises(AuthError):
        await svc.authenticate(email="a@b.com", password="wrong")
