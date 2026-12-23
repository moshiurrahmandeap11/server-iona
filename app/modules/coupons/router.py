"""Public router for coupon validation."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, get_current_user_optional
from app.modules.coupons.schemas import CouponValidateRequest, CouponValidateResponse
from app.modules.coupons.service import validate_coupon_public

router = APIRouter(prefix="/coupons", tags=["coupons"])


@router.post(
    "/validate",
    response_model=CouponValidateResponse,
    operation_id="validate_coupon",
    summary="Validate a coupon code against cart subtotal and items",
)
async def validate_coupon(
    payload: CouponValidateRequest,
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> CouponValidateResponse:
    return await validate_coupon_public(
        session,
        payload,
        user_id=current_user.id if current_user is not None else None,
    )
