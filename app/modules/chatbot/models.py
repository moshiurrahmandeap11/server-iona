"""SQLModel tables for chatbot knowledge base (pgvector) and chat history."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy import Column, DateTime, Index, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field

from app.modules.chatbot.enums import (
    BotType,
    ConversationStatus,
    KnowledgeDocType,
)
from app.shared.base_model import BaseTable, utc_now

JSON_TYPE = sa.JSON().with_variant(JSONB(), "postgresql")
EMBEDDING_DIM = 768

# HNSW index note for PostgreSQL 13 + pgvector 0.8.2:
# Applied via Alembic migration on PostgreSQL:
#   CREATE INDEX ix_knowledge_chunks_embedding_hnsw
#   ON knowledge_chunks USING hnsw (embedding vector_cosine_ops);


class KnowledgeDocument(BaseTable, table=True):
    """Curated bilingual store knowledge (FAQ, policy, size guide, custom)."""

    __tablename__ = "knowledge_documents"  # type: ignore[assignment]

    type: str = Field(
        default=KnowledgeDocType.FAQ.value,
        max_length=32,
        nullable=False,
        index=True,
    )
    title: str = Field(max_length=200, nullable=False)
    title_bn: str = Field(max_length=200, nullable=False)
    content: str = Field(sa_type=Text(), nullable=False)  # type: ignore[arg-type]
    is_active: bool = Field(default=True, nullable=False, index=True)
    updated_by: uuid.UUID | None = Field(
        default=None,
        foreign_key="users.id",
        nullable=True,
    )


class KnowledgeChunk(BaseTable, table=True):
    """Embedded chunk for hybrid RAG retrieval (pgvector + trigram/keyword)."""

    __tablename__ = "knowledge_chunks"  # type: ignore[assignment]
    __table_args__ = (
        Index("ix_knowledge_chunks_source", "source_type", "source_id"),
    )

    source_type: str = Field(max_length=32, nullable=False, index=True)  # product | document
    source_id: uuid.UUID = Field(nullable=False, index=True)
    content: str = Field(sa_type=Text(), nullable=False)  # type: ignore[arg-type]
    embedding: list[float] | None = Field(
        default=None,
        sa_column=Column(Vector(EMBEDDING_DIM), nullable=True),
    )
    metadata_: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column("metadata", JSON_TYPE, nullable=False, default=dict),
    )


class ChatConversation(BaseTable, table=True):
    """Conversation thread for customer or admin AI chatbot."""

    __tablename__ = "chat_conversations"  # type: ignore[assignment]

    bot: str = Field(
        default=BotType.CUSTOMER.value,
        max_length=20,
        nullable=False,
        index=True,
    )
    user_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="users.id",
        nullable=True,
        index=True,
    )
    guest_token_hash: str | None = Field(
        default=None,
        max_length=64,
        nullable=True,
        index=True,
    )
    title: str = Field(default="নতুন কথোপকথন", max_length=200, nullable=False)
    status: str = Field(
        default=ConversationStatus.ACTIVE.value,
        max_length=24,
        nullable=False,
        index=True,
    )
    flagged_count: int = Field(default=0, nullable=False)
    last_message_at: datetime = Field(
        default_factory=utc_now,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": False, "index": True},
    )


class ChatMessage(BaseTable, table=True):
    """Single message (user/assistant/tool) with guardrail flags and usage telemetry."""

    __tablename__ = "chat_messages"  # type: ignore[assignment]

    conversation_id: uuid.UUID = Field(
        foreign_key="chat_conversations.id",
        nullable=False,
        index=True,
    )
    role: str = Field(max_length=20, nullable=False, index=True)
    content: str = Field(sa_type=Text(), nullable=False)  # type: ignore[arg-type]
    structured_payload: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSON_TYPE, nullable=True),
    )
    tool_name: str | None = Field(default=None, max_length=80, nullable=True)
    tool_payload: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSON_TYPE, nullable=True),
    )
    guardrail_flags: list[str] = Field(
        default_factory=list,
        sa_column=Column(JSON_TYPE, nullable=False, default=list),
    )
    tokens_in: int = Field(default=0, nullable=False)
    tokens_out: int = Field(default=0, nullable=False)
    latency_ms: int = Field(default=0, nullable=False)
    feedback: str | None = Field(default=None, max_length=10, nullable=True)
