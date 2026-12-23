"""Admin HTTP routes for payments and bKash Personal advance verification."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.payments import service as pay_service
from app.modules.payments.schemas import (
    PaymentRead,
    PaymentRefundRequest,
    PaymentRejectRequest,
    PendingVerificationItem,
)
from app.shared.pagination import Page

router = APIRouter(prefix="/admin/payments", tags=["admin-payments"])


@router.get(
    "",
    response_model=Page[PaymentRead],
    operation_id="admin_list_payments",
    summary="List payment records",
)
async def admin_list_payments(
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    method: str | None = Query(default=None, max_length=32),
    order_id: UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _actor: CurrentUser = Depends(require_permission("payment:read")),
    session: AsyncSession = Depends(get_session),
) -> Page[PaymentRead]:
    return await pay_service.list_admin_payments(
        session,
        status=status_filter,
        method=method,
        order_id=order_id,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/pending-verification",
    response_model=Page[PendingVerificationItem],
    operation_id="admin_list_pending_bkash",
    summary="List unverified bKash Personal payments with customer contact info",
)
async def admin_list_pending_verifications(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _actor: CurrentUser = Depends(require_permission("payment:read")),
    session: AsyncSession = Depends(get_session),
) -> Page[PendingVerificationItem]:
    return await pay_service.list_pending_verifications(session, page=page, page_size=page_size)


@router.post(
    "/{payment_id}/verify",
    response_model=PaymentRead,
    operation_id="admin_verify_payment",
    summary="Verify a bKash payment and confirm pending order",
)
async def admin_verify_payment(
    payment_id: UUID,
    actor: CurrentUser = Depends(require_permission("payment:verify")),
    session: AsyncSession = Depends(get_session),
) -> PaymentRead:
    return await pay_service.verify_payment(session, actor_id=actor.id, payment_id=payment_id)


@router.post(
    "/{payment_id}/reject",
    response_model=PaymentRead,
    operation_id="admin_reject_payment",
    summary="Reject a bKash payment with reason (no auto-cancel)",
)
async def admin_reject_payment(
    payment_id: UUID,
    payload: PaymentRejectRequest,
    actor: CurrentUser = Depends(require_permission("payment:verify")),
    session: AsyncSession = Depends(get_session),
) -> PaymentRead:
    return await pay_service.reject_payment(
        session, actor_id=actor.id, payment_id=payment_id, reason=payload.reason
    )


@router.post(
    "/{payment_id}/collect",
    response_model=PaymentRead,
    operation_id="admin_collect_cod_payment",
    summary="Mark a COD payment as collected",
)
async def admin_collect_cod(
    payment_id: UUID,
    actor: CurrentUser = Depends(require_permission("payment:verify")),
    session: AsyncSession = Depends(get_session),
) -> PaymentRead:
    return await pay_service.collect_cod_payment(
        session, actor_id=actor.id, payment_id=payment_id
    )


@router.post(
    "/{payment_id}/refund",
    response_model=PaymentRead,
    operation_id="admin_refund_payment",
    summary="Mark a verified or collected payment as refunded",
)
async def admin_refund_payment(
    payment_id: UUID,
    payload: PaymentRefundRequest,
    actor: CurrentUser = Depends(require_permission("payment:refund")),
    session: AsyncSession = Depends(get_session),
) -> PaymentRead:
    return await pay_service.refund_payment(
        session, actor_id=actor.id, payment_id=payment_id, note=payload.note
    )
