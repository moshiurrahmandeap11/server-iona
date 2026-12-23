"""Payments service: bKash Personal verification/rejection/retry & COD collection."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.service import record_audit
from app.modules.orders import repository as order_repo
from app.modules.orders import service as order_service
from app.modules.orders.enums import OrderPaymentStatus, OrderStatus
from app.modules.orders.exceptions import OrderNotFoundError
from app.modules.payments import repository as pay_repo
from app.modules.payments.enums import PaymentMethod, PaymentPurpose, PaymentStatus
from app.modules.payments.exceptions import (
    DuplicateTrxIdError,
    InvalidPaymentStateError,
    PaymentNotFoundError,
)
from app.modules.payments.models import Payment
from app.modules.payments.schemas import (
    BkashRetryRequest,
    PaymentRead,
    PendingVerificationItem,
)
from app.shared.base_model import utc_now
from app.shared.pagination import Page


async def list_admin_payments(
    session: AsyncSession,
    *,
    status: str | None = None,
    method: str | None = None,
    order_id: UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[PaymentRead]:
    rows, total = await pay_repo.list_payments(
        session,
        status=status,
        method=method,
        order_id=order_id,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return Page.create(
        items=[PaymentRead.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


async def list_pending_verifications(
    session: AsyncSession, *, page: int = 1, page_size: int = 20
) -> Page[PendingVerificationItem]:
    pairs, total = await pay_repo.list_pending_verifications(
        session, offset=(page - 1) * page_size, limit=page_size
    )
    items = [
        PendingVerificationItem(
            **PaymentRead.model_validate(payment).model_dump(),
            order_number=order.order_number,
            order_status=order.status,
            customer_name=order.customer_name,
            customer_phone=order.customer_phone,
            contact_attempts=order.contact_attempts,
            last_contacted_at=order.last_contacted_at,
        )
        for payment, order in pairs
    ]
    return Page.create(items=items, total=total, page=page, page_size=page_size)


async def verify_payment(
    session: AsyncSession, *, actor_id: UUID, payment_id: UUID
) -> PaymentRead:
    """Verify a bKash payment, update order advance/cod_due, and confirm pending order."""
    payment = await pay_repo.get_by_id(session, payment_id)
    if payment is None:
        raise PaymentNotFoundError()
    if payment.method != PaymentMethod.BKASH_MANUAL.value:
        raise InvalidPaymentStateError("শুধুমাত্র বিকাশ পেমেন্ট যাচাই করা যাবে।")
    if payment.status != PaymentStatus.PENDING_VERIFICATION.value:
        raise InvalidPaymentStateError()

    order = await order_repo.get_order_by_id(session, payment.order_id)
    if order is None:
        raise OrderNotFoundError()

    now = utc_now()
    payment.status = PaymentStatus.VERIFIED.value
    payment.verified_by = actor_id
    payment.verified_at = now
    payment.rejection_reason = None
    payment.updated_at = now
    session.add(payment)

    order.advance_paid += payment.amount
    order.cod_due = max(0, order.total - order.advance_paid)
    if order.advance_paid >= order.total:
        order.payment_status = OrderPaymentStatus.PAID.value
    else:
        order.payment_status = OrderPaymentStatus.PARTIAL_PAID.value
    order.updated_at = now
    session.add(order)

    if order.status == OrderStatus.PENDING.value:
        await order_service.transition_order_status(
            session,
            order,
            OrderStatus.CONFIRMED,
            actor_id=actor_id,
            note=f"bKash payment verified (TrxID: {payment.bkash_trx_id})",
            commit=False,
        )

    await record_audit(
        session,
        actor_id=actor_id,
        action="payment.verified",
        entity_type="payment",
        entity_id=payment.id,
        after={"order_id": str(order.id), "trx_id": payment.bkash_trx_id, "amount": payment.amount},
    )
    await session.commit()
    await session.refresh(payment)
    return PaymentRead.model_validate(payment)


async def reject_payment(
    session: AsyncSession,
    *,
    actor_id: UUID,
    payment_id: UUID,
    reason: str,
) -> PaymentRead:
    """Reject a bKash TrxID (NO auto-cancel; customer can retry with a new TrxID)."""
    payment = await pay_repo.get_by_id(session, payment_id)
    if payment is None:
        raise PaymentNotFoundError()
    if payment.method != PaymentMethod.BKASH_MANUAL.value:
        raise InvalidPaymentStateError("শুধুমাত্র বিকাশ পেমেন্ট বাতিল করা যাবে।")
    if payment.status != PaymentStatus.PENDING_VERIFICATION.value:
        raise InvalidPaymentStateError()

    order = await order_repo.get_order_by_id(session, payment.order_id)
    if order is None:
        raise OrderNotFoundError()

    now = utc_now()
    payment.status = PaymentStatus.REJECTED.value
    payment.verified_by = actor_id
    payment.verified_at = now
    payment.rejection_reason = reason.strip()
    payment.updated_at = now
    session.add(payment)

    if order.advance_paid == 0:
        order.payment_status = OrderPaymentStatus.UNPAID.value
        order.updated_at = now
        session.add(order)

    await record_audit(
        session,
        actor_id=actor_id,
        action="payment.rejected",
        entity_type="payment",
        entity_id=payment.id,
        after={"order_id": str(order.id), "reason": reason.strip()},
    )
    await session.commit()
    await session.refresh(payment)
    return PaymentRead.model_validate(payment)


async def collect_cod_payment(
    session: AsyncSession, *, actor_id: UUID, payment_id: UUID
) -> PaymentRead:
    payment = await pay_repo.get_by_id(session, payment_id)
    if payment is None:
        raise PaymentNotFoundError()
    if payment.method != PaymentMethod.COD.value:
        raise InvalidPaymentStateError("শুধুমাত্র COD পেমেন্ট সংগ্রহ নিশ্চিত করা যাবে।")
    if payment.status != PaymentStatus.PENDING.value:
        raise InvalidPaymentStateError()

    order = await order_repo.get_order_by_id(session, payment.order_id)
    if order is None:
        raise OrderNotFoundError()

    now = utc_now()
    payment.status = PaymentStatus.COLLECTED.value
    payment.collected_at = now
    payment.updated_at = now
    session.add(payment)

    order.cod_due = max(0, order.cod_due - payment.amount)
    if order.cod_due == 0 and order.advance_paid >= order.advance_required:
        order.payment_status = OrderPaymentStatus.PAID.value
    order.updated_at = now
    session.add(order)

    await record_audit(
        session,
        actor_id=actor_id,
        action="payment.cod_collected",
        entity_type="payment",
        entity_id=payment.id,
        after={"order_id": str(order.id), "amount": payment.amount},
    )
    await session.commit()
    await session.refresh(payment)
    return PaymentRead.model_validate(payment)


async def refund_payment(
    session: AsyncSession,
    *,
    actor_id: UUID,
    payment_id: UUID,
    note: str | None = None,
) -> PaymentRead:
    payment = await pay_repo.get_by_id(session, payment_id)
    if payment is None:
        raise PaymentNotFoundError()
    if payment.status not in (PaymentStatus.VERIFIED.value, PaymentStatus.COLLECTED.value):
        raise InvalidPaymentStateError("শুধুমাত্র যাচাইকৃত বা সংগৃহীত পেমেন্ট রিফান্ড করা যাবে।")

    order = await order_repo.get_order_by_id(session, payment.order_id)
    if order is None:
        raise OrderNotFoundError()

    now = utc_now()
    payment.status = PaymentStatus.REFUNDED.value
    meta = dict(payment.meta or {})
    if note:
        meta["refund_note"] = note.strip()
    meta["refunded_by"] = str(actor_id)
    meta["refunded_at"] = now.isoformat()
    payment.meta = meta
    payment.updated_at = now
    session.add(payment)

    order.payment_status = OrderPaymentStatus.REFUNDED.value
    order.updated_at = now
    session.add(order)

    await record_audit(
        session,
        actor_id=actor_id,
        action="payment.refunded",
        entity_type="payment",
        entity_id=payment.id,
        after={"order_id": str(order.id), "note": note},
    )
    await session.commit()
    await session.refresh(payment)
    return PaymentRead.model_validate(payment)


async def retry_bkash_payment(
    session: AsyncSession,
    *,
    order_number: str,
    payload: BkashRetryRequest,
) -> PaymentRead:
    """Allow customer to submit a new bKash TrxID after rejection (phone verified)."""
    order = await order_repo.get_order_by_number(session, order_number)
    if order is None or order.customer_phone != payload.phone:
        raise OrderNotFoundError()

    if order.advance_required <= order.advance_paid:
        raise InvalidPaymentStateError("এই অর্ডারের অগ্রিম পেমেন্ট ইতিমধ্যে সম্পন্ন হয়েছে।")

    if await pay_repo.get_by_trx_id(session, payload.bkash_trx_id) is not None:
        raise DuplicateTrxIdError()

    latest = await pay_repo.get_latest_bkash_for_order(session, order.id)
    if latest is not None and latest.status == PaymentStatus.PENDING_VERIFICATION.value:
        raise InvalidPaymentStateError("আপনার পূর্বের TrxID টি এখনো যাচাইয়ের অপেক্ষায় আছে।")

    purpose = (
        PaymentPurpose.FULL_ORDER.value
        if order.payment_method == "bkash_full"
        else PaymentPurpose.DELIVERY_ADVANCE.value
    )
    amount = max(0, order.advance_required - order.advance_paid)
    new_payment = Payment(
        order_id=order.id,
        method=PaymentMethod.BKASH_MANUAL.value,
        purpose=purpose,
        amount=amount,
        status=PaymentStatus.PENDING_VERIFICATION.value,
        bkash_sender_number=payload.bkash_sender_number,
        bkash_trx_id=payload.bkash_trx_id,
        meta={"retry": True},
    )
    session.add(new_payment)
    order.payment_status = OrderPaymentStatus.PENDING_VERIFICATION.value
    order.updated_at = utc_now()
    session.add(order)

    await session.commit()
    await session.refresh(new_payment)
    return PaymentRead.model_validate(new_payment)
