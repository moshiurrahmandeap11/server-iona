"""Repository for chatbot conversations, messages, and knowledge documents."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.chatbot.models import ChatConversation, ChatMessage, KnowledgeDocument


class ChatbotRepository:
    """Data access layer for `chat_conversations`, `chat_messages`, `knowledge_documents`."""

    async def create_conversation(
        self,
        session: AsyncSession,
        conv: ChatConversation,
    ) -> ChatConversation:
        session.add(conv)
        await session.flush()
        return conv

    async def get_conversation(
        self,
        session: AsyncSession,
        conversation_id: uuid.UUID,
    ) -> ChatConversation | None:
        return await session.get(ChatConversation, conversation_id)

    async def delete_conversation(
        self,
        session: AsyncSession,
        conv: ChatConversation,
    ) -> None:
        await session.execute(
            delete(ChatMessage).where(col(ChatMessage.conversation_id) == conv.id)
        )
        await session.delete(conv)
        await session.flush()

    async def list_user_conversations(
        self,
        session: AsyncSession,
        user_id: uuid.UUID,
        *,
        bot: str = "customer",
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[ChatConversation], int]:
        count_stmt = (
            select(func.count())
            .select_from(ChatConversation)
            .where(col(ChatConversation.user_id) == user_id, col(ChatConversation.bot) == bot)
        )
        data_stmt = (
            select(ChatConversation)
            .where(col(ChatConversation.user_id) == user_id, col(ChatConversation.bot) == bot)
            .order_by(col(ChatConversation.last_message_at).desc())
            .offset(offset)
            .limit(limit)
        )
        total = int((await session.execute(count_stmt)).scalar_one())
        rows = list((await session.execute(data_stmt)).scalars().all())
        return rows, total

    async def create_message(self, session: AsyncSession, msg: ChatMessage) -> ChatMessage:
        session.add(msg)
        await session.flush()
        return msg

    async def get_message(
        self,
        session: AsyncSession,
        message_id: uuid.UUID,
    ) -> ChatMessage | None:
        return await session.get(ChatMessage, message_id)

    async def list_messages(
        self,
        session: AsyncSession,
        conversation_id: uuid.UUID,
    ) -> list[ChatMessage]:
        stmt = (
            select(ChatMessage)
            .where(col(ChatMessage.conversation_id) == conversation_id)
            .order_by(col(ChatMessage.created_at).asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def list_logs(
        self,
        session: AsyncSession,
        *,
        flagged_only: bool = False,
        offset: int = 0,
        limit: int = 30,
    ) -> tuple[list[ChatMessage], int]:
        count_stmt = select(func.count()).select_from(ChatMessage)
        data_stmt = select(ChatMessage).order_by(col(ChatMessage.created_at).desc())
        if flagged_only:
            dialect = session.get_bind().dialect.name
            if dialect == "postgresql":
                cond = func.jsonb_array_length(col(ChatMessage.guardrail_flags)) > 0
            elif dialect == "sqlite":
                cond = func.json_array_length(col(ChatMessage.guardrail_flags)) > 0
            else:
                cond = func.json_array_length(col(ChatMessage.guardrail_flags)) > 0
            count_stmt = count_stmt.where(cond)
            data_stmt = data_stmt.where(cond)
        total = int((await session.execute(count_stmt)).scalar_one())
        rows = list((await session.execute(data_stmt.offset(offset).limit(limit))).scalars().all())
        return rows, total

    async def create_knowledge_doc(
        self,
        session: AsyncSession,
        doc: KnowledgeDocument,
    ) -> KnowledgeDocument:
        session.add(doc)
        await session.flush()
        return doc

    async def get_knowledge_doc(
        self,
        session: AsyncSession,
        doc_id: uuid.UUID,
    ) -> KnowledgeDocument | None:
        return await session.get(KnowledgeDocument, doc_id)

    async def list_knowledge_docs(
        self,
        session: AsyncSession,
        *,
        doc_type: str | None = None,
        is_active: bool | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[KnowledgeDocument], int]:
        conditions = []
        if doc_type:
            conditions.append(col(KnowledgeDocument.type) == doc_type)
        if is_active is not None:
            conditions.append(col(KnowledgeDocument.is_active) == is_active)

        count_stmt = select(func.count()).select_from(KnowledgeDocument)
        data_stmt = select(KnowledgeDocument).order_by(col(KnowledgeDocument.updated_at).desc())
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            data_stmt = data_stmt.where(*conditions)

        total = int((await session.execute(count_stmt)).scalar_one())
        rows = list((await session.execute(data_stmt.offset(offset).limit(limit))).scalars().all())
        return rows, total

    async def delete_knowledge_doc(
        self,
        session: AsyncSession,
        doc: KnowledgeDocument,
    ) -> None:
        await session.delete(doc)
        await session.flush()
