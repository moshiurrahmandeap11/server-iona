"""Admin in-app notifications router."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_staff
from app.modules.notifications.schemas import (
    MarkAllReadResponse,
    NotificationRead,
    UnreadCountResponse,
)
from app.modules.notifications.service import (
    list_for_staff,
    mark_all_read,
    mark_read,
    unread_count,
)
from app.shared.pagination import Page

router = APIRouter(prefix="/admin/notifications", tags=["admin-notifications"])


@router.get(
    "",
    response_model=Page[NotificationRead],
    operation_id="admin_list_notifications",
    summary="List staff in-app notifications",
)
async def admin_list_notifications(
    unread_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: CurrentUser = Depends(require_staff),
    session: AsyncSession = Depends(get_session),
) -> Page[NotificationRead]:
    return await list_for_staff(
        session,
        user_id=current_user.id,
        role_keys=tuple(current_user.roles),
        unread_only=unread_only,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/unread-count",
    response_model=UnreadCountResponse,
    operation_id="admin_notifications_unread_count",
    summary="Get unread notification count for staff",
)
async def admin_notifications_unread_count(
    current_user: CurrentUser = Depends(require_staff),
    session: AsyncSession = Depends(get_session),
) -> UnreadCountResponse:
    count = await unread_count(
        session,
        user_id=current_user.id,
        role_keys=tuple(current_user.roles),
    )
    return UnreadCountResponse(unread_count=count)


@router.post(
    "/{notification_id}/read",
    response_model=NotificationRead,
    operation_id="admin_mark_notification_read",
    summary="Mark a notification as read",
)
async def admin_mark_notification_read(
    notification_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_staff),
    session: AsyncSession = Depends(get_session),
) -> NotificationRead:
    return await mark_read(
        session,
        notification_id,
        user_id=current_user.id,
        role_keys=tuple(current_user.roles),
    )


@router.post(
    "/read-all",
    response_model=MarkAllReadResponse,
    operation_id="admin_mark_all_notifications_read",
    summary="Mark all visible staff notifications as read",
)
async def admin_mark_all_notifications_read(
    current_user: CurrentUser = Depends(require_staff),
    session: AsyncSession = Depends(get_session),
) -> MarkAllReadResponse:
    updated = await mark_all_read(
        session,
        user_id=current_user.id,
        role_keys=tuple(current_user.roles),
    )
    return MarkAllReadResponse(updated_count=updated)
