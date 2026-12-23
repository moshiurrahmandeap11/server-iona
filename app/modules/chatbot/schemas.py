"""Pydantic schemas for chatbot APIs and knowledge base management."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.chatbot.enums import ChatFeedback, KnowledgeDocType


class ConversationCreateRequest(BaseModel):
    """Start a new chatbot conversation."""

    title: str | None = Field(default=None, max_length=200)


class ChatMessageSendRequest(BaseModel):
    """User message sent to a chatbot conversation (SSE streaming endpoint)."""

    message: str = Field(min_length=1, max_length=1000)


class ChatFeedbackRequest(BaseModel):
    """Thumbs up/down feedback on an assistant message."""

    feedback: ChatFeedback


class ChatMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    structured_payload: dict[str, Any] | None = None
    tool_name: str | None = None
    guardrail_flags: list[str] = Field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    feedback: str | None = None
    created_at: datetime


class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bot: str
    user_id: uuid.UUID | None = None
    title: str
    status: str
    flagged_count: int = 0
    last_message_at: datetime
    created_at: datetime


class ConversationDetailRead(ConversationRead):
    messages: list[ChatMessageRead] = Field(default_factory=list)


class KnowledgeDocumentCreateRequest(BaseModel):
    type: KnowledgeDocType = KnowledgeDocType.FAQ
    title: str = Field(min_length=1, max_length=200)
    title_bn: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=50_000)
    is_active: bool = True


class KnowledgeDocumentUpdateRequest(BaseModel):
    type: KnowledgeDocType | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    title_bn: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=50_000)
    is_active: bool | None = None


class KnowledgeDocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: str
    title: str
    title_bn: str
    content: str
    is_active: bool
    updated_by: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class ReindexResponse(BaseModel):
    documents_indexed: int
    products_indexed: int
    chunks_created: int


class ChatLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    tool_name: str | None = None
    guardrail_flags: list[str] = Field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    feedback: str | None = None
    created_at: datetime
