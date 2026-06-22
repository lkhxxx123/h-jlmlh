from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=100)
    system_prompt: str | None = None
    # Optional explicit binding to a template. If null, the server picks the
    # active template (whichever is enabled, deterministically the oldest).
    agent_template_id: UUID | None = None


class ConversationUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    model: str | None = None
    system_prompt: str | None = None


class ConversationOut(BaseModel):
    id: str
    user_id: str
    title: str
    model: str
    system_prompt: str | None
    agent_template_id: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("id", "user_id", mode="before")
    @classmethod
    def _coerce_uuid(cls, v: Any) -> str:
        if isinstance(v, UUID):
            return str(v)
        return v

    @field_validator("agent_template_id", mode="before")
    @classmethod
    def _coerce_template(cls, v: Any) -> str | None:
        if v is None:
            return None
        return str(v) if isinstance(v, UUID) else v

    model_config = ConfigDict(from_attributes=True)


class SendMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=10000)
    model: str | None = None
