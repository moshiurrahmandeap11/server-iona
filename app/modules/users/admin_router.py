"""Admin HTTP routes for user management (`/admin/users`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.users import service as user_service
from app.modules.users.schemas import (
    AdminUserDetailResponse,
    AdminUserListItem,
    AdminUserRolesUpdateRequest,
    AdminUserStatusUpdateRequest,
)
from app.shared.pagination import Page

router = APIRouter(prefix="/admin/users", tags=["admin-users"])


@router.get(
    "",
    response_model=Page[AdminUserListItem],
    operation_id="admin_list_users",
    summary="List users with search, role, and status filters",
)
async def admin_list_users(
    search: str | None = Query(default=None, max_length=120),
    status: str | None = Query(default=None, max_length=20),
    role: str | None = Query(default=None, max_length=60),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _actor: CurrentUser = Depends(require_permission("user:read")),
    session: AsyncSession = Depends(get_session),
) -> Page[AdminUserListItem]:
    return await user_service.admin_list_users(
        session,
        search=search,
        status=status,
        role_key=role,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{user_id}",
    response_model=AdminUserDetailResponse,
    operation_id="admin_get_user",
    summary="Get full user details including roles, permissions, and addresses",
)
async def admin_get_user(
    user_id: UUID,
    _actor: CurrentUser = Depends(require_permission("user:read")),
    session: AsyncSession = Depends(get_session),
) -> AdminUserDetailResponse:
    return await user_service.admin_get_user_detail(session, user_id)


@router.patch(
    "/{user_id}/status",
    response_model=AdminUserDetailResponse,
    operation_id="admin_update_user_status",
    summary="Activate, suspend, or soft-delete a user",
)
async def admin_update_user_status(
    user_id: UUID,
    payload: AdminUserStatusUpdateRequest,
    actor: CurrentUser = Depends(require_permission("user:update")),
    session: AsyncSession = Depends(get_session),
) -> AdminUserDetailResponse:
    return await user_service.admin_update_user_status(
        session,
        actor=actor,
        target_user_id=user_id,
        new_status=payload.status,
    )


@router.put(
    "/{user_id}/roles",
    response_model=AdminUserDetailResponse,
    operation_id="admin_assign_user_roles",
    summary="Replace roles assigned to a user",
)
async def admin_assign_user_roles(
    user_id: UUID,
    payload: AdminUserRolesUpdateRequest,
    actor: CurrentUser = Depends(require_permission("role:assign")),
    session: AsyncSession = Depends(get_session),
) -> AdminUserDetailResponse:
    return await user_service.admin_assign_user_roles(
        session,
        actor=actor,
        target_user_id=user_id,
        role_keys=payload.roles,
    )
