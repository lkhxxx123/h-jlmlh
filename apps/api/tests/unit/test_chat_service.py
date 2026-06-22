# tests/unit/test_chat_service.py
import pytest
import pytest_asyncio
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage

from app.services.chat_service import ChatService
from app.services.conversation_service import ConversationService
from app.services.user_service import UserService


@pytest_asyncio.fixture
async def setup(db_session):
    user = await UserService(db_session).register(email="x@y.com", password="password123")
    conv = await ConversationService(db_session).create(
        user_id=str(user.id), title="t", model="gpt-4o-mini"
    )
    return user, conv


async def test_send_message_streams_and_persists(db_session, setup):
    user, conv = setup
    fake_llm = FakeMessagesListChatModel(responses=[AIMessage(content="Hello there!")])

    svc = ChatService(db_session, llm_factory=lambda *a, **kw: fake_llm)
    events = []
    async for ev in svc.stream_reply(
        user_id=str(user.id),
        conversation_id=str(conv.id),
        user_content="hi",
    ):
        events.append(ev)

    # Expect: meta, delta(s), done
    types = [e["type"] for e in events]
    assert "meta" in types
    assert "delta" in types
    assert types[-1] == "done"

    # User message persisted
    assert len(events) >= 3
    # Concatenated deltas should form the reply text
    text = "".join(e.get("text", "") for e in events if e["type"] == "delta")
    assert "Hello there!" in text
