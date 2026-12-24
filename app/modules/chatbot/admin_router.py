"""Admin chatbot router: copilot SSE, knowledge base CRUD, reindex, and chat logs."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.chatbot.enums import BotType
from app.modules.chatbot.schemas import (
    ChatLogRead,
    ChatMessageRead,
    ChatMessageSendRequest,
    ConversationCreateRequest,
    ConversationRead,
    KnowledgeDocumentCreateRequest,
    KnowledgeDocumentRead,
    KnowledgeDocumentUpdateRequest,
    ReindexResponse,
)
from app.modules.chatbot.service import (
    create_conversation,
    create_knowledge_doc,
    delete_admin_conversation,
    delete_knowledge_doc,
    get_admin_conversation_messages,
    list_admin_conversations,
    list_chat_logs,
    list_knowledge_docs,
    stream_admin_reply,
    trigger_reindex,
    update_knowledge_doc,
)
from app.modules.chatbot.sse import SSE_HEADERS
from app.shared.pagination import Page

router = APIRouter(prefix="/admin", tags=["admin-chatbot"])


@router.post(
    "/chat/conversations",
    response_model=ConversationRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_create_chat_conversation",
    summary="Start a new admin copilot conversation",
)
async def admin_start_conversation(
    payload: ConversationCreateRequest,
    current_user: CurrentUser = Depends(require_permission("chatbot:use")),
    session: AsyncSession = Depends(get_session),
) -> ConversationRead:
    return await create_conversation(
        session,
        bot=BotType.ADMIN,
        user_id=current_user.id,
        title=payload.title,
    )


@router.get(
    "/chat/conversations",
    response_model=Page[ConversationRead],
    operation_id="admin_list_chat_conversations",
    summary="List admin copilot conversation history",
)
async def admin_list_conversations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    current_user: CurrentUser = Depends(require_permission("chatbot:use")),
    session: AsyncSession = Depends(get_session),
) -> Page[ConversationRead]:
    return await list_admin_conversations(
        session,
        user_id=current_user.id,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/chat/conversations/{conversation_id}/messages",
    response_model=list[ChatMessageRead],
    operation_id="admin_get_chat_conversation_messages",
    summary="Get message history for an admin copilot conversation",
)
async def admin_get_conversation_messages(
    conversation_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_permission("chatbot:use")),
    session: AsyncSession = Depends(get_session),
) -> list[ChatMessageRead]:
    return await get_admin_conversation_messages(
        session,
        conversation_id=conversation_id,
        user=current_user,
    )


@router.delete(
    "/chat/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="admin_delete_chat_conversation",
    summary="Delete an admin copilot conversation and its messages",
)
async def admin_delete_conversation_route(
    conversation_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_permission("chatbot:use")),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await delete_admin_conversation(
        session,
        conversation_id=conversation_id,
        user=current_user,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/chat/conversations/{conversation_id}/messages",
    operation_id="admin_send_chat_message",
    summary="Send message to admin AI copilot (SSE stream)",
)
async def admin_send_message(
    conversation_id: uuid.UUID,
    payload: ChatMessageSendRequest,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("chatbot:use")),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    generator = stream_admin_reply(
        session,
        conversation_id=conversation_id,
        user=current_user,
        raw_message=payload.message,
        request=request,
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.get(
    "/chat/logs",
    response_model=Page[ChatLogRead],
    operation_id="admin_list_chat_logs",
    summary="List chatbot message & guardrail logs",
)
async def admin_list_chat_logs(
    flagged_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    _current_user: CurrentUser = Depends(require_permission("chatbot:manage")),
    session: AsyncSession = Depends(get_session),
) -> Page[ChatLogRead]:
    return await list_chat_logs(session, flagged_only=flagged_only, page=page, page_size=page_size)


@router.get(
    "/knowledge",
    response_model=Page[KnowledgeDocumentRead],
    operation_id="admin_list_knowledge_docs",
    summary="List RAG knowledge base documents",
)
async def admin_list_knowledge(
    doc_type: str | None = Query(default=None, alias="type"),
    is_active: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _current_user: CurrentUser = Depends(require_permission("chatbot:manage")),
    session: AsyncSession = Depends(get_session),
) -> Page[KnowledgeDocumentRead]:
    return await list_knowledge_docs(
        session, doc_type=doc_type, is_active=is_active, page=page, page_size=page_size
    )


@router.post(
    "/knowledge",
    response_model=KnowledgeDocumentRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_create_knowledge_doc",
    summary="Create and index a knowledge base document",
)
async def admin_create_knowledge(
    payload: KnowledgeDocumentCreateRequest,
    current_user: CurrentUser = Depends(require_permission("chatbot:manage")),
    session: AsyncSession = Depends(get_session),
) -> KnowledgeDocumentRead:
    return await create_knowledge_doc(session, payload, updated_by=current_user.id)


@router.patch(
    "/knowledge/{doc_id}",
    response_model=KnowledgeDocumentRead,
    operation_id="admin_update_knowledge_doc",
    summary="Update and re-index a knowledge base document",
)
async def admin_update_knowledge(
    doc_id: uuid.UUID,
    payload: KnowledgeDocumentUpdateRequest,
    current_user: CurrentUser = Depends(require_permission("chatbot:manage")),
    session: AsyncSession = Depends(get_session),
) -> KnowledgeDocumentRead:
    return await update_knowledge_doc(session, doc_id, payload, updated_by=current_user.id)


@router.delete(
    "/knowledge/{doc_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="admin_delete_knowledge_doc",
    summary="Delete a knowledge base document and its chunks",
)
async def admin_delete_knowledge(
    doc_id: uuid.UUID,
    _current_user: CurrentUser = Depends(require_permission("chatbot:manage")),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await delete_knowledge_doc(session, doc_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/knowledge/reindex",
    response_model=ReindexResponse,
    operation_id="admin_reindex_knowledge",
    summary="Reindex all active knowledge documents and products",
)
async def admin_reindex_knowledge(
    _current_user: CurrentUser = Depends(require_permission("chatbot:manage")),
    session: AsyncSession = Depends(get_session),
) -> ReindexResponse:
    return await trigger_reindex(session)
