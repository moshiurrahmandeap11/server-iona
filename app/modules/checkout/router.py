"""Public checkout, shipping zones, and payment methods routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, get_current_user_optional
from app.core.rate_limit import rate_limit
from app.core.security import CART_COOKIE_NAME
from app.modules.checkout import service as checkout_service
from app.modules.checkout.schemas import (
    CheckoutQuoteRequest,
    CheckoutQuoteResponse,
    CheckoutSubmitRequest,
    CheckoutSubmitResponse,
    PaymentMethodsResponse,
    ShippingZoneRead,
)

router = APIRouter(tags=["checkout"])


@router.get(
    "/shipping-zones",
    response_model=list[ShippingZoneRead],
    operation_id="list_shipping_zones",
    summary="List active Netrokona-based delivery zones and charges",
)
async def list_shipping_zones(
    session: AsyncSession = Depends(get_session),
) -> list[ShippingZoneRead]:
    return await checkout_service.list_public_zones(session)


@router.get(
    "/payment-methods",
    response_model=PaymentMethodsResponse,
    operation_id="get_payment_methods",
    summary="Get active payment methods including live bKash Personal number",
)
async def get_payment_methods(
    session: AsyncSession = Depends(get_session),
) -> PaymentMethodsResponse:
    return await checkout_service.get_payment_methods(session)


@router.post(
    "/checkout/quote",
    response_model=CheckoutQuoteResponse,
    operation_id="checkout_quote",
    summary="Calculate live totals, coupon discount, delivery charge, and bKash advance split",
)
async def checkout_quote(
    payload: CheckoutQuoteRequest,
    request: Request,
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> CheckoutQuoteResponse:
    return await checkout_service.quote_checkout(
        session,
        user_id=current_user.id if current_user else None,
        guest_token=request.cookies.get(CART_COOKIE_NAME),
        payload=payload,
    )


@router.post(
    "/checkout",
    response_model=CheckoutSubmitResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="checkout_submit",
    summary="Submit checkout order atomically (requires Idempotency-Key header)",
    dependencies=[Depends(rate_limit(scope="checkout", limit=10, window_seconds=60))],
)
async def checkout_submit(
    payload: CheckoutSubmitRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: CurrentUser | None = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
) -> CheckoutSubmitResponse:
    return await checkout_service.submit_checkout(
        session,
        user_id=current_user.id if current_user else None,
        guest_token=request.cookies.get(CART_COOKIE_NAME),
        idempotency_key=idempotency_key,
        payload=payload,
    )
