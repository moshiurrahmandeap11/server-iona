"""Admin router for managing coupons and viewing usage logs."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.coupons.schemas import (
    CouponCreateRequest,
    CouponRead,
    CouponUpdateRequest,
    CouponUsageRead,
)
from app.modules.coupons.service import (
    create_coupon,
    delete_coupon,
    get_coupon,
    list_coupon_usages,
    list_coupons,
    update_coupon,
)
from app.shared.pagination import Page

router = APIRouter(prefix="/admin/coupons", tags=["admin-coupons"])


@router.get(
    "",
    response_model=Page[CouponRead],
    operation_id="admin_list_coupons",
    summary="List coupons",
)
async def admin_list_coupons(
    is_active: bool | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _current_user: CurrentUser = Depends(require_permission("coupon:read")),
    session: AsyncSession = Depends(get_session),
) -> Page[CouponRead]:
    return await list_coupons(
        session,
        is_active=is_active,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.post(
    "",
    response_model=CouponRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_create_coupon",
    summary="Create a new coupon",
)
async def admin_create_coupon(
    payload: CouponCreateRequest,
    current_user: CurrentUser = Depends(require_permission("coupon:create")),
    session: AsyncSession = Depends(get_session),
) -> CouponRead:
    return await create_coupon(session, payload, created_by=current_user.id)


@router.get(
    "/{coupon_id}",
    response_model=CouponRead,
    operation_id="admin_get_coupon",
    summary="Get coupon details",
)
async def admin_get_coupon(
    coupon_id: uuid.UUID,
    _current_user: CurrentUser = Depends(require_permission("coupon:read")),
    session: AsyncSession = Depends(get_session),
) -> CouponRead:
    return await get_coupon(session, coupon_id)


@router.patch(
    "/{coupon_id}",
    response_model=CouponRead,
    operation_id="admin_update_coupon",
    summary="Update an existing coupon",
)
async def admin_update_coupon(
    coupon_id: uuid.UUID,
    payload: CouponUpdateRequest,
    _current_user: CurrentUser = Depends(require_permission("coupon:update")),
    session: AsyncSession = Depends(get_session),
) -> CouponRead:
    return await update_coupon(session, coupon_id, payload)


@router.delete(
    "/{coupon_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="admin_delete_coupon",
    summary="Delete a coupon",
)
async def admin_delete_coupon(
    coupon_id: uuid.UUID,
    _current_user: CurrentUser = Depends(require_permission("coupon:delete")),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await delete_coupon(session, coupon_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{coupon_id}/usages",
    response_model=Page[CouponUsageRead],
    operation_id="admin_list_coupon_usages",
    summary="List redemptions for a coupon",
)
async def admin_list_coupon_usages(
    coupon_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _current_user: CurrentUser = Depends(require_permission("coupon:read")),
    session: AsyncSession = Depends(get_session),
) -> Page[CouponUsageRead]:
    return await list_coupon_usages(
        session,
        coupon_id,
        page=page,
        page_size=page_size,
    )
