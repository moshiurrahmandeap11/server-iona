"""Staff inbox API routes for live customer support chat."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exceptions import ForbiddenError
from app.core.permissions import CurrentUser, has_permission, require_permission
from app.modules.support.enums import SupportThreadStatus
from app.modules.support.schemas import (
    SupportMessageCreate,
    SupportMessageRead,
    SupportThreadAdminUpdate,
    SupportThreadDetail,
    SupportThreadSummary,
)
from app.modules.support.service import SupportService
from app.modules.support.sse import build_sse_response
from app.shared.pagination import Page

admin_router = APIRouter(prefix="/admin/support", tags=["admin:support"])


def get_support_service() -> SupportService:
    """Dependency provider for SupportService."""
    return SupportService()


@admin_router.get(
    "/threads",
    response_model=Page[SupportThreadSummary],
    operation_id="admin_list_support_threads",
    summary="List support threads in staff inbox",
)
async def admin_list_support_threads(
    thread_status: SupportThreadStatus | None = Query(default=None, alias="status"),
    assigned_to: uuid.UUID | None = Query(default=None),
    unassigned_only: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("support:read")),
    service: SupportService = Depends(get_support_service),
) -> Page[SupportThreadSummary]:
    return await service.list_admin_threads(
        session,
        status=thread_status,
        assigned_to=assigned_to,
        unassigned_only=unassigned_only,
        q=q,
        page=page,
        page_size=page_size,
    )


@admin_router.get(
    "/threads/{thread_id}",
    response_model=SupportThreadDetail,
    operation_id="admin_get_support_thread",
    summary="Get support thread details and messages",
)
async def admin_get_support_thread(
    thread_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("support:read")),
    service: SupportService = Depends(get_support_service),
) -> SupportThreadDetail:
    return await service.get_admin_thread(session, thread_id=thread_id)


@admin_router.post(
    "/threads/{thread_id}/messages",
    response_model=SupportMessageRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_reply_support_thread",
    summary="Send a staff reply in a support thread",
)
async def admin_reply_support_thread(
    thread_id: uuid.UUID,
    payload: SupportMessageCreate,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser = Depends(require_permission("support:reply")),
    service: SupportService = Depends(get_support_service),
) -> SupportMessageRead:
    return await service.post_admin_reply(
        session,
        thread_id=thread_id,
        admin_id=current_user.id,
        payload=payload,
    )


@admin_router.patch(
    "/threads/{thread_id}",
    response_model=SupportThreadSummary,
    operation_id="admin_update_support_thread",
    summary="Assign or update status of a support thread",
)
async def admin_update_support_thread(
    thread_id: uuid.UUID,
    payload: SupportThreadAdminUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser = Depends(require_permission("support:read")),
    service: SupportService = Depends(get_support_service),
) -> SupportThreadSummary:
    fields_set = payload.model_fields_set
    if "assigned_to" in fields_set and not (
        current_user.is_super_admin or has_permission(current_user.permissions, "support:assign")
    ):
        raise ForbiddenError("চ্যাট অ্যাসাইন করার জন্য 'support:assign' অনুমতি প্রয়োজন।")

    if "status" in fields_set and payload.status is not None:
        needs_close = payload.status in {SupportThreadStatus.CLOSED, SupportThreadStatus.RESOLVED}
        required = "support:close" if needs_close else "support:assign"
        if not (current_user.is_super_admin or has_permission(current_user.permissions, required)):
            raise ForbiddenError(f"স্ট্যাটাস পরিবর্তনের জন্য '{required}' অনুমতি প্রয়োজন।")

    return await service.update_admin_thread(session, thread_id=thread_id, payload=payload)


@admin_router.get(
    "/threads/{thread_id}/stream",
    operation_id="admin_stream_support_thread",
    summary="Stream live support thread events for staff via SSE",
)
async def admin_stream_support_thread(
    thread_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("support:read")),
    service: SupportService = Depends(get_support_service),
) -> StreamingResponse:
    await service.get_admin_thread(session, thread_id=thread_id)
    return build_sse_response(service.broker.subscribe(thread_id))
