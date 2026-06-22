import pytest
import pytest_asyncio
from app.services.conversation_service import ConversationService, ConversationNotFound
from app.services.user_service import UserService


@pytest_asyncio.fixture
async def user_id(db_session):
    u = await UserService(db_session).register(email="c@d.com", password="password123")
    return str(u.id)


@pytest_asyncio.fixture
async def svc(db_session):
    return ConversationService(db_session)


@pytest.mark.asyncio
async def test_create_conversation(svc, user_id):
    conv = await svc.create(user_id=user_id, title="Hello", model="gpt-4o-mini")
    assert conv.id
    assert conv.title == "Hello"
    assert str(conv.user_id) == user_id


@pytest.mark.asyncio
async def test_list_only_users_own(svc, user_id):
    await svc.create(user_id=user_id, title="mine")
    items = await svc.list_for_user(user_id=user_id)
    assert len(items) == 1
    assert str(items[0].user_id) == user_id


@pytest.mark.asyncio
async def test_get_or_404_user_isolation(svc, user_id):
    conv = await svc.create(user_id=user_id, title="x")
    with pytest.raises(ConversationNotFound):
        await svc.get_for_user(
            conversation_id=str(conv.id),
            user_id="00000000-0000-0000-0000-000000000099",
        )
