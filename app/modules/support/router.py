"""Customer-facing live support chat routes (guest cookie + logged-in user)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, get_current_user_optional
from app.core.security import SUPPORT_COOKIE_NAME
from app.modules.support.schemas import (
    SupportMessageCreate,
    SupportMessageRead,
    SupportThreadCreate,
    SupportThreadDetail,
    SupportThreadSummary,
)
from app.modules.support.service import SupportService, set_support_guest_cookie
from app.modules.support.sse import build_sse_response
from app.shared.pagination import Page

router = APIRouter(prefix="/support", tags=["support"])


def get_support_service() -> SupportService:
    """Dependency provider for SupportService."""
    return SupportService()


@router.post(
    "/threads",
    response_model=SupportThreadDetail,
    status_code=status.HTTP_201_CREATED,
    operation_id="create_support_thread",
    summary="Start a new live support chat thread",
)
async def create_support_thread(
    payload: SupportThreadCreate,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    service: SupportService = Depends(get_support_service),
) -> SupportThreadDetail:
    guest_token = request.cookies.get(SUPPORT_COOKIE_NAME)
    detail, new_guest_token = await service.create_thread(
        session,
        payload=payload,
        current_user=current_user,
        existing_guest_token=guest_token,
    )
    if new_guest_token is not None:
        set_support_guest_cookie(response, new_guest_token)
    return detail


@router.get(
    "/threads",
    response_model=Page[SupportThreadSummary],
    operation_id="list_my_support_threads",
    summary="List the current customer's support threads",
)
async def list_my_support_threads(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    service: SupportService = Depends(get_support_service),
) -> Page[SupportThreadSummary]:
    guest_token = request.cookies.get(SUPPORT_COOKIE_NAME)
    return await service.list_customer_threads(
        session,
        current_user=current_user,
        guest_token=guest_token,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/threads/{thread_id}",
    response_model=SupportThreadDetail,
    operation_id="get_my_support_thread",
    summary="Get a support thread and its messages",
)
async def get_my_support_thread(
    thread_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    service: SupportService = Depends(get_support_service),
) -> SupportThreadDetail:
    guest_token = request.cookies.get(SUPPORT_COOKIE_NAME)
    return await service.get_customer_thread(
        session,
        thread_id=thread_id,
        current_user=current_user,
        guest_token=guest_token,
    )


@router.post(
    "/threads/{thread_id}/messages",
    response_model=SupportMessageRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="post_customer_support_message",
    summary="Send a message in your support thread",
)
async def post_customer_support_message(
    thread_id: uuid.UUID,
    payload: SupportMessageCreate,
    request: Request,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    service: SupportService = Depends(get_support_service),
) -> SupportMessageRead:
    guest_token = request.cookies.get(SUPPORT_COOKIE_NAME)
    return await service.post_customer_message(
        session,
        thread_id=thread_id,
        payload=payload,
        current_user=current_user,
        guest_token=guest_token,
    )


@router.get(
    "/threads/{thread_id}/stream",
    operation_id="stream_customer_support_thread",
    summary="Stream live support messages via SSE",
)
async def stream_customer_support_thread(
    thread_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    service: SupportService = Depends(get_support_service),
) -> StreamingResponse:
    guest_token = request.cookies.get(SUPPORT_COOKIE_NAME)
    await service.verify_customer_stream_access(
        session,
        thread_id=thread_id,
        current_user=current_user,
        guest_token=guest_token,
    )
    return build_sse_response(service.broker.subscribe(thread_id))
