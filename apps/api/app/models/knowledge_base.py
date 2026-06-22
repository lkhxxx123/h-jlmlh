"""Knowledge base — a reference to an external RAG / search API.
Stored config (url + encrypted api_key) is passed to the kb_tool at agent
runtime so the LLM can call the user's existing knowledge service."""
from sqlalchemy import Boolean, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPkMixin


class KnowledgeBase(Base, UUIDPkMixin, TimestampMixin):
    __tablename__ = "knowledge_bases"

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_url: Mapped[str] = mapped_column(String(500), nullable=False)
    # Stored as Fernet-encrypted ciphertext (base64 string). Decrypted on read
    # when the kb_tool is built for an active template.
    api_key_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    # response_format hint: how the kb_tool should parse the response.
    # "auto" tries common shapes ("results", "documents", top-level array),
    # anything else is treated as a JSON pointer like "data.items".
    response_format: Mapped[str] = mapped_column(String(50), nullable=False, default="auto")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
