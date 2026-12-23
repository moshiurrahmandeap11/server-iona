"""Admin HTTP routes for RBAC roles and permissions."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.rbac import service as rbac_service
from app.modules.rbac.schemas import (
    PermissionResponse,
    RoleCreateRequest,
    RolePermissionsUpdateRequest,
    RoleResponse,
    RoleUpdateRequest,
)

router = APIRouter(prefix="/admin", tags=["rbac"])


@router.get(
    "/permissions",
    response_model=list[PermissionResponse],
    operation_id="admin_list_permissions",
    summary="List all available RBAC permissions",
)
async def list_permissions(
    _actor: CurrentUser = Depends(require_permission("role:read")),
    session: AsyncSession = Depends(get_session),
) -> list[PermissionResponse]:
    return await rbac_service.list_permissions(session)


@router.get(
    "/roles",
    response_model=list[RoleResponse],
    operation_id="admin_list_roles",
    summary="List all RBAC roles",
)
async def list_roles(
    _actor: CurrentUser = Depends(require_permission("role:read")),
    session: AsyncSession = Depends(get_session),
) -> list[RoleResponse]:
    return await rbac_service.list_roles(session)


@router.post(
    "/roles",
    response_model=RoleResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_create_role",
    summary="Create a custom RBAC role",
)
async def create_role(
    payload: RoleCreateRequest,
    actor: CurrentUser = Depends(require_permission("role:manage")),
    session: AsyncSession = Depends(get_session),
) -> RoleResponse:
    return await rbac_service.create_role(session, actor, payload)


@router.get(
    "/roles/{role_id}",
    response_model=RoleResponse,
    operation_id="admin_get_role",
    summary="Get RBAC role details",
)
async def get_role(
    role_id: UUID,
    _actor: CurrentUser = Depends(require_permission("role:read")),
    session: AsyncSession = Depends(get_session),
) -> RoleResponse:
    return await rbac_service.get_role(session, role_id)


@router.patch(
    "/roles/{role_id}",
    response_model=RoleResponse,
    operation_id="admin_update_role",
    summary="Update RBAC role metadata",
)
async def update_role(
    role_id: UUID,
    payload: RoleUpdateRequest,
    _actor: CurrentUser = Depends(require_permission("role:manage")),
    session: AsyncSession = Depends(get_session),
) -> RoleResponse:
    return await rbac_service.update_role(session, role_id, payload)


@router.delete(
    "/roles/{role_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="admin_delete_role",
    summary="Delete a custom unused RBAC role",
)
async def delete_role(
    role_id: UUID,
    _actor: CurrentUser = Depends(require_permission("role:manage")),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await rbac_service.delete_role(session, role_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/roles/{role_id}/permissions",
    response_model=RoleResponse,
    operation_id="admin_set_role_permissions",
    summary="Replace all permissions assigned to a role",
)
async def set_role_permissions(
    role_id: UUID,
    payload: RolePermissionsUpdateRequest,
    actor: CurrentUser = Depends(require_permission("role:manage")),
    session: AsyncSession = Depends(get_session),
) -> RoleResponse:
    return await rbac_service.set_role_permissions(session, actor, role_id, payload)
