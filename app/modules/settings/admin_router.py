"""Admin router for managing site settings."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.settings.schemas import AdminSettingsResponse, SettingsUpdateRequest
from app.modules.settings.service import list_admin_settings, update_settings

router = APIRouter(prefix="/admin/settings", tags=["admin-settings"])


@router.get(
    "",
    response_model=AdminSettingsResponse,
    operation_id="admin_get_settings",
    summary="List all site settings",
)
async def admin_get_settings(
    _current_user: CurrentUser = Depends(require_permission("settings:read")),
    session: AsyncSession = Depends(get_session),
) -> AdminSettingsResponse:
    return await list_admin_settings(session)


@router.patch(
    "",
    response_model=AdminSettingsResponse,
    operation_id="admin_update_settings",
    summary="Update one or more site settings",
)
async def admin_update_settings(
    payload: SettingsUpdateRequest,
    current_user: CurrentUser = Depends(require_permission("settings:update")),
    session: AsyncSession = Depends(get_session),
) -> AdminSettingsResponse:
    return await update_settings(
        session,
        payload.settings,
        updated_by=current_user.id,
    )
