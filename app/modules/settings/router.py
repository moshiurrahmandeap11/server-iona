"""Public router for store settings."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.modules.settings.schemas import PublicSettingsResponse
from app.modules.settings.service import get_public_settings

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get(
    "/public",
    response_model=PublicSettingsResponse,
    operation_id="get_public_settings",
    summary="Get publicly exposed store settings",
)
async def read_public_settings(
    session: AsyncSession = Depends(get_session),
) -> PublicSettingsResponse:
    data = await get_public_settings(session)
    return PublicSettingsResponse(settings=data)
