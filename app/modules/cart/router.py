"""Public & authenticated shopping cart HTTP routes (`/cart`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_session
from app.core.permissions import CurrentUser, get_current_user_optional
from app.core.security import CART_COOKIE_NAME
from app.modules.cart import service as cart_service
from app.modules.cart.schemas import (
    CartCouponRequest,
    CartItemAddRequest,
    CartItemUpdateRequest,
    CartResponse,
)

router = APIRouter(prefix="/cart", tags=["cart"])


def _set_cart_cookie(response: Response, raw_token: str) -> None:
    response.set_cookie(
        key=CART_COOKIE_NAME,
        value=raw_token,
        max_age=cart_service.CART_TTL_DAYS * 86400,
        path="/",
        domain=settings.cookie_domain_or_none,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="lax",
    )


@router.get(
    "",
    response_model=CartResponse,
    operation_id="get_cart",
    summary="Get current cart with live catalog prices",
)
async def get_cart(
    request: Request,
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> CartResponse:
    cart = await cart_service.get_existing_cart(
        session,
        user_id=current_user.id if current_user else None,
        guest_token=request.cookies.get(CART_COOKIE_NAME),
    )
    return await cart_service.build_cart_response(
        session, cart, user_id=current_user.id if current_user else None
    )


@router.post(
    "/items",
    response_model=CartResponse,
    operation_id="add_cart_item",
    summary="Add a product variant to the cart",
)
async def add_cart_item(
    payload: CartItemAddRequest,
    request: Request,
    response: Response,
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> CartResponse:
    cart_resp, new_guest_token = await cart_service.add_item(
        session,
        user_id=current_user.id if current_user else None,
        guest_token=request.cookies.get(CART_COOKIE_NAME),
        payload=payload,
    )
    if new_guest_token:
        _set_cart_cookie(response, new_guest_token)
    return cart_resp


@router.patch(
    "/items/{item_id}",
    response_model=CartResponse,
    operation_id="update_cart_item",
    summary="Update quantity of a cart line item",
)
async def update_cart_item(
    item_id: UUID,
    payload: CartItemUpdateRequest,
    request: Request,
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> CartResponse:
    return await cart_service.update_item(
        session,
        user_id=current_user.id if current_user else None,
        guest_token=request.cookies.get(CART_COOKIE_NAME),
        item_id=item_id,
        payload=payload,
    )


@router.delete(
    "/items/{item_id}",
    response_model=CartResponse,
    operation_id="remove_cart_item",
    summary="Remove a line item from the cart",
)
async def remove_cart_item(
    item_id: UUID,
    request: Request,
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> CartResponse:
    return await cart_service.remove_item(
        session,
        user_id=current_user.id if current_user else None,
        guest_token=request.cookies.get(CART_COOKIE_NAME),
        item_id=item_id,
    )


@router.post(
    "/coupon",
    response_model=CartResponse,
    operation_id="apply_cart_coupon",
    summary="Apply a discount coupon code to the cart",
)
async def apply_cart_coupon(
    payload: CartCouponRequest,
    request: Request,
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> CartResponse:
    return await cart_service.apply_coupon(
        session,
        user_id=current_user.id if current_user else None,
        guest_token=request.cookies.get(CART_COOKIE_NAME),
        code=payload.code,
    )


@router.delete(
    "/coupon",
    response_model=CartResponse,
    operation_id="remove_cart_coupon",
    summary="Remove applied coupon from the cart",
)
async def remove_cart_coupon(
    request: Request,
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> CartResponse:
    return await cart_service.remove_coupon(
        session,
        user_id=current_user.id if current_user else None,
        guest_token=request.cookies.get(CART_COOKIE_NAME),
    )
