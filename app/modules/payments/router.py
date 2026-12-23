"""Public payment retry route for rejected bKash TrxIDs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.rate_limit import rate_limit
from app.modules.payments import service as pay_service
from app.modules.payments.schemas import BkashRetryRequest, PaymentRead

router = APIRouter(tags=["payments"])


@router.post(
    "/orders/{order_number}/bkash-retry",
    response_model=PaymentRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="retry_order_bkash_payment",
    summary="Submit a fresh bKash TrxID after rejection (verified by order number + phone)",
    dependencies=[Depends(rate_limit(scope="bkash_retry", limit=5, window_seconds=300))],
)
async def retry_bkash_payment(
    order_number: str,
    payload: BkashRetryRequest,
    session: AsyncSession = Depends(get_session),
) -> PaymentRead:
    return await pay_service.retry_bkash_payment(
        session, order_number=order_number, payload=payload
    )
