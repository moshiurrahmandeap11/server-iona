"""Public and authenticated order tracking HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, get_current_user
from app.core.rate_limit import rate_limit
from app.modules.tracking import service as tracking_service
from app.modules.tracking.schemas import (
    CustomerTrackingResponse,
    PublicTrackingResponse,
    PublicTrackRequest,
)

router = APIRouter(tags=["tracking"])


@router.post(
    "/track",
    response_model=PublicTrackingResponse,
    operation_id="public_track_order",
    summary="Track an order publicly using order_number and matching phone",
    dependencies=[Depends(rate_limit(scope="public_track", limit=20, window_seconds=60))],
)
async def public_track_order(
    payload: PublicTrackRequest,
    session: AsyncSession = Depends(get_session),
) -> PublicTrackingResponse:
    return await tracking_service.track_public(
        session, order_number=payload.order_number, phone=payload.phone
    )


@router.get(
    "/me/orders/{order_number}/tracking",
    response_model=CustomerTrackingResponse,
    operation_id="get_my_order_tracking",
    summary="Get full tracking timeline for an order owned by the authenticated customer",
)
async def get_my_order_tracking(
    order_number: str,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> CustomerTrackingResponse:
    return await tracking_service.track_for_owner(
        session, user_id=current_user.id, order_number=order_number
    )
