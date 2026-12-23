"""Admin CRUD routes for Netrokona delivery zones (`/admin/shipping-zones`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.checkout import service as checkout_service
from app.modules.checkout.schemas import (
    ShippingZoneCreateRequest,
    ShippingZoneRead,
    ShippingZoneUpdateRequest,
)

router = APIRouter(prefix="/admin/shipping-zones", tags=["admin-shipping-zones"])


@router.get(
    "",
    response_model=list[ShippingZoneRead],
    operation_id="admin_list_shipping_zones",
    summary="List all shipping zones including inactive ones",
)
async def admin_list_zones(
    _actor: CurrentUser = Depends(require_permission("settings:read")),
    session: AsyncSession = Depends(get_session),
) -> list[ShippingZoneRead]:
    return await checkout_service.list_admin_zones(session)


@router.post(
    "",
    response_model=ShippingZoneRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_create_shipping_zone",
    summary="Create a shipping zone",
)
async def admin_create_zone(
    payload: ShippingZoneCreateRequest,
    _actor: CurrentUser = Depends(require_permission("settings:update")),
    session: AsyncSession = Depends(get_session),
) -> ShippingZoneRead:
    return await checkout_service.create_zone(session, payload)


@router.patch(
    "/{zone_id}",
    response_model=ShippingZoneRead,
    operation_id="admin_update_shipping_zone",
    summary="Update a shipping zone or delivery charge",
)
async def admin_update_zone(
    zone_id: UUID,
    payload: ShippingZoneUpdateRequest,
    _actor: CurrentUser = Depends(require_permission("settings:update")),
    session: AsyncSession = Depends(get_session),
) -> ShippingZoneRead:
    return await checkout_service.update_zone(session, zone_id, payload)


@router.delete(
    "/{zone_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="admin_delete_shipping_zone",
    summary="Delete a shipping zone",
)
async def admin_delete_zone(
    zone_id: UUID,
    _actor: CurrentUser = Depends(require_permission("settings:update")),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await checkout_service.delete_zone(session, zone_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
