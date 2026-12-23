"""Admin HTTP routes for manual courier shipments."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.shipping import service as ship_service
from app.modules.shipping.schemas import (
    ShipmentEventCreateRequest,
    ShipmentRead,
    ShipmentUpdateRequest,
    ShipOrderRequest,
)
from app.shared.pagination import Page

router = APIRouter(prefix="/admin", tags=["admin-shipping"])


@router.post(
    "/orders/{order_id}/ship",
    response_model=ShipmentRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_ship_order",
    summary="Create manual courier shipment and mark order as shipped",
)
async def admin_ship_order(
    order_id: UUID,
    payload: ShipOrderRequest,
    actor: CurrentUser = Depends(require_permission("shipment:create")),
    session: AsyncSession = Depends(get_session),
) -> ShipmentRead:
    return await ship_service.ship_order(
        session, actor_id=actor.id, order_id=order_id, payload=payload
    )


@router.get(
    "/shipments",
    response_model=Page[ShipmentRead],
    operation_id="admin_list_shipments",
    summary="List shipments",
)
async def admin_list_shipments(
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    courier_name: str | None = Query(default=None, max_length=100),
    order_id: UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _actor: CurrentUser = Depends(require_permission("shipment:read")),
    session: AsyncSession = Depends(get_session),
) -> Page[ShipmentRead]:
    return await ship_service.list_admin_shipments(
        session,
        status=status_filter,
        courier_name=courier_name,
        order_id=order_id,
        page=page,
        page_size=page_size,
    )


@router.patch(
    "/shipments/{shipment_id}",
    response_model=ShipmentRead,
    operation_id="admin_update_shipment",
    summary="Update manual shipment details or status",
)
async def admin_update_shipment(
    shipment_id: UUID,
    payload: ShipmentUpdateRequest,
    actor: CurrentUser = Depends(require_permission("shipment:update")),
    session: AsyncSession = Depends(get_session),
) -> ShipmentRead:
    return await ship_service.update_shipment(
        session, actor_id=actor.id, shipment_id=shipment_id, payload=payload
    )


@router.post(
    "/shipments/{shipment_id}/events",
    response_model=ShipmentRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_add_shipment_event",
    summary="Append a manual tracking event to a shipment",
)
async def admin_add_shipment_event(
    shipment_id: UUID,
    payload: ShipmentEventCreateRequest,
    actor: CurrentUser = Depends(require_permission("shipment:update")),
    session: AsyncSession = Depends(get_session),
) -> ShipmentRead:
    return await ship_service.add_shipment_event(
        session, actor_id=actor.id, shipment_id=shipment_id, payload=payload
    )
