"""Customer HTTP routes for orders (`/me/orders`)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, get_current_user
from app.modules.orders import service as order_service
from app.modules.orders.schemas import (
    CustomerCancelOrderRequest,
    OrderDetailRead,
    OrderSummaryRead,
)
from app.shared.pagination import Page

router = APIRouter(prefix="/me/orders", tags=["orders"])


@router.get(
    "",
    response_model=Page[OrderSummaryRead],
    operation_id="list_my_orders",
    summary="List authenticated customer's orders",
)
async def list_my_orders(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Page[OrderSummaryRead]:
    return await order_service.list_my_orders(
        session, user_id=current_user.id, page=page, page_size=page_size
    )


@router.get(
    "/{order_number}",
    response_model=OrderDetailRead,
    operation_id="get_my_order",
    summary="Get order detail for authenticated owner",
)
async def get_my_order(
    order_number: str,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> OrderDetailRead:
    return await order_service.get_my_order(
        session, user_id=current_user.id, order_number=order_number
    )


@router.post(
    "/{order_number}/cancel",
    response_model=OrderDetailRead,
    operation_id="cancel_my_order",
    summary="Cancel a pending order owned by the authenticated customer",
)
async def cancel_my_order(
    order_number: str,
    payload: CustomerCancelOrderRequest,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> OrderDetailRead:
    return await order_service.cancel_my_order(
        session,
        user_id=current_user.id,
        order_number=order_number,
        reason=payload.reason,
    )
