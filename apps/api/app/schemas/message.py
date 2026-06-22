from datetime import datetime
from pydantic import BaseModel, field_validator
from typing import Any
from uuid import UUID


class ToolCallOut(BaseModel):
    id: str
    name: str
    args: dict[str, Any]


class MessageOut(BaseModel):
    id: str
    conversation_id: str
    role: str
    content: str
    tool_calls: list[ToolCallOut] | None = None
    tool_call_id: str | None = None
    # Populated only for assistant messages that ran through the Jlmlh
    # agent. null for older messages or pre-streaming assistant turns.
    tokens_in: int | None = None
    tokens_out: int | None = None
    created_at: datetime

    @field_validator("id", "conversation_id", mode="before")
    @classmethod
    def _coerce_uuid(cls, v: Any) -> str:
        if isinstance(v, UUID):
            return str(v)
        return v

    class Config:
        from_attributes = True
