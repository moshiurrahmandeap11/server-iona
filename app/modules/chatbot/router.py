"""Customer chatbot router (SSE streaming + guest cookie + ownership enforcement)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_session
from app.core.permissions import CurrentUser, get_current_user, get_current_user_optional
from app.core.security import generate_opaque_token, hash_token
from app.modules.chatbot.enums import BotType
from app.modules.chatbot.schemas import (
    ChatFeedbackRequest,
    ChatMessageRead,
    ChatMessageSendRequest,
    ConversationCreateRequest,
    ConversationDetailRead,
    ConversationRead,
)
from app.modules.chatbot.service import (
    CHAT_COOKIE_NAME,
    create_conversation,
    get_conversation_detail,
    list_my_conversations,
    stream_customer_reply,
    submit_message_feedback,
)
from app.modules.chatbot.sse import SSE_HEADERS
from app.shared.pagination import Page

router = APIRouter(tags=["chatbot"])


def _set_guest_chat_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=CHAT_COOKIE_NAME,
        value=token,
        max_age=30 * 86400,
        path="/",
        domain=settings.cookie_domain_or_none,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="lax",
    )


@router.post(
    "/chat/conversations",
    response_model=ConversationRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="create_customer_chat_conversation",
    summary="Start a new customer AI chatbot conversation",
)
async def start_customer_conversation(
    payload: ConversationCreateRequest,
    request: Request,
    response: Response,
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> ConversationRead:
    guest_hash: str | None = None
    if current_user is None:
        raw_token = request.cookies.get(CHAT_COOKIE_NAME) or generate_opaque_token(32)
        guest_hash = hash_token(raw_token)
        _set_guest_chat_cookie(response, raw_token)

    return await create_conversation(
        session,
        bot=BotType.CUSTOMER,
        user_id=current_user.id if current_user is not None else None,
        guest_token_hash=guest_hash,
        title=payload.title,
    )


@router.post(
    "/chat/conversations/{conversation_id}/messages",
    operation_id="send_customer_chat_message",
    summary="Send message to customer AI chatbot (SSE stream)",
)
async def send_customer_message(
    conversation_id: uuid.UUID,
    payload: ChatMessageSendRequest,
    request: Request,
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    guest_token = request.cookies.get(CHAT_COOKIE_NAME)
    generator = stream_customer_reply(
        session,
        conversation_id=conversation_id,
        raw_message=payload.message,
        user_id=current_user.id if current_user is not None else None,
        guest_token=guest_token,
        request=request,
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.get(
    "/chat/conversations/{conversation_id}",
    response_model=ConversationDetailRead,
    operation_id="get_customer_chat_conversation",
    summary="Get customer chatbot conversation and message history",
)
async def get_customer_conversation(
    conversation_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> ConversationDetailRead:
    return await get_conversation_detail(
        session,
        conversation_id,
        bot=BotType.CUSTOMER,
        user_id=current_user.id if current_user is not None else None,
        guest_token=request.cookies.get(CHAT_COOKIE_NAME),
    )


@router.get(
    "/me/chat/conversations",
    response_model=Page[ConversationRead],
    operation_id="list_my_chat_conversations",
    summary="List authenticated customer's AI chat conversations",
)
async def get_my_conversations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Page[ConversationRead]:
    return await list_my_conversations(session, current_user.id, page=page, page_size=page_size)


@router.post(
    "/chat/messages/{message_id}/feedback",
    response_model=ChatMessageRead,
    operation_id="submit_chat_message_feedback",
    summary="Submit thumbs up/down feedback on an assistant message",
)
async def post_message_feedback(
    message_id: uuid.UUID,
    payload: ChatFeedbackRequest,
    request: Request,
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> ChatMessageRead:
    return await submit_message_feedback(
        session,
        message_id,
        payload,
        user_id=current_user.id if current_user is not None else None,
        guest_token=request.cookies.get(CHAT_COOKIE_NAME),
    )
