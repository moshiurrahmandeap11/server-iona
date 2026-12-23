"""Admin router for inventory management."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.inventory.schemas import (
    InventoryAdjustRequest,
    InventoryAdjustResponse,
    InventoryItemRead,
    StockMovementRead,
)
from app.modules.inventory.service import (
    admin_adjust_inventory,
    list_inventory,
    list_variant_movements,
)
from app.shared.pagination import Page

router = APIRouter(prefix="/admin/inventory", tags=["admin-inventory"])


@router.get(
    "",
    response_model=Page[InventoryItemRead],
    operation_id="admin_list_inventory",
    summary="List variant inventory with optional low-stock filter",
)
async def admin_list_inventory(
    low_stock: bool = Query(default=False),
    search: str | None = Query(default=None, max_length=120),
    is_active: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _current_user: CurrentUser = Depends(require_permission("inventory:read")),
    session: AsyncSession = Depends(get_session),
) -> Page[InventoryItemRead]:
    return await list_inventory(
        session,
        low_stock_only=low_stock,
        search=search,
        is_active=is_active,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/adjust",
    response_model=InventoryAdjustResponse,
    operation_id="admin_adjust_inventory",
    summary="Adjust stock quantity for a variant",
)
async def admin_adjust_inventory_route(
    payload: InventoryAdjustRequest,
    current_user: CurrentUser = Depends(require_permission("inventory:adjust")),
    session: AsyncSession = Depends(get_session),
) -> InventoryAdjustResponse:
    return await admin_adjust_inventory(
        session,
        payload,
        actor_id=current_user.id,
    )


@router.get(
    "/{variant_id}/movements",
    response_model=Page[StockMovementRead],
    operation_id="admin_list_stock_movements",
    summary="List stock movements for a product variant",
)
async def admin_list_stock_movements(
    variant_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _current_user: CurrentUser = Depends(require_permission("inventory:read")),
    session: AsyncSession = Depends(get_session),
) -> Page[StockMovementRead]:
    return await list_variant_movements(
        session,
        variant_id,
        page=page,
        page_size=page_size,
    )
