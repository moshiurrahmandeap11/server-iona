"""Orders service: lifecycle transitions, side effects, manual orders, CSV, invoices."""

from __future__ import annotations

import csv
import html
import io
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.modules.audit.service import record_audit
from app.modules.catalog.service import CatalogService
from app.modules.coupons.schemas import CouponLineItem
from app.modules.coupons.service import consume_coupon_locked, release_coupon_usage
from app.modules.inventory.enums import StockMovementType
from app.modules.inventory.service import (
    commit_reserved_stock,
    release_stock,
    reserve_stock,
    restock_or_return,
)
from app.modules.orders import repository as order_repo
from app.modules.orders.enums import (
    OrderPaymentMethod,
    OrderPaymentStatus,
    OrderStatus,
)
from app.modules.orders.exceptions import (
    OrderCannotBeCancelledError,
    OrderNotFoundError,
)
from app.modules.orders.models import Order, OrderItem, OrderStatusHistory
from app.modules.orders.schemas import (
    AdminBulkStatusRequest,
    AdminBulkStatusResponse,
    AdminManualOrderCreateRequest,
    AdminOrderPatchRequest,
    OrderDetailRead,
    OrderItemRead,
    OrderStatusHistoryRead,
    OrderSummaryRead,
)
from app.modules.orders.state_machine import assert_valid_transition
from app.modules.payments.enums import PaymentMethod, PaymentPurpose, PaymentStatus
from app.modules.payments.exceptions import DuplicateTrxIdError
from app.modules.payments.models import Payment
from app.modules.payments.repository import get_by_trx_id, list_by_order
from app.modules.payments.schemas import normalize_bkash_trx_id
from app.shared.base_model import utc_now
from app.shared.ids import generate_order_number
from app.shared.pagination import Page

_catalog_service = CatalogService()


async def generate_unique_order_number(session: AsyncSession) -> str:
    for _ in range(10):
        candidate = generate_order_number()
        if await order_repo.get_order_by_number(session, candidate) is None:
            return candidate
    return f"{generate_order_number()}{int(utc_now().timestamp()) % 10}"


async def build_order_detail(session: AsyncSession, order: Order) -> OrderDetailRead:
    items = await order_repo.list_items_for_order(session, order.id)
    history = await order_repo.list_status_history(session, order.id)
    return OrderDetailRead(
        id=order.id,
        order_number=order.order_number,
        user_id=order.user_id,
        customer_name=order.customer_name,
        customer_phone=order.customer_phone,
        customer_email=order.customer_email,
        shipping_address=order.shipping_address,
        shipping_zone_id=order.shipping_zone_id,
        coupon_code=order.coupon_code,
        subtotal=order.subtotal,
        discount_total=order.discount_total,
        delivery_charge=order.delivery_charge,
        total=order.total,
        advance_required=order.advance_required,
        advance_paid=order.advance_paid,
        cod_due=order.cod_due,
        payment_method=order.payment_method,
        payment_status=order.payment_status,
        status=order.status,
        source=order.source,
        external_ref=order.external_ref,
        customer_note=order.customer_note,
        internal_note=order.internal_note,
        contact_attempts=order.contact_attempts,
        last_contacted_at=order.last_contacted_at,
        items=[OrderItemRead.model_validate(i) for i in items],
        status_history=[OrderStatusHistoryRead.model_validate(h) for h in history],
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


async def add_status_history(
    session: AsyncSession,
    *,
    order_id: UUID,
    from_status: str | None,
    to_status: str,
    changed_by: UUID | None,
    note: str | None = None,
) -> OrderStatusHistory:
    entry = OrderStatusHistory(
        order_id=order_id,
        from_status=from_status,
        to_status=to_status,
        changed_by=changed_by,
        note=note,
    )
    session.add(entry)
    await session.flush()
    return entry


async def _apply_status_side_effects(
    session: AsyncSession,
    *,
    order: Order,
    from_status: str,
    to_status: OrderStatus,
    actor_id: UUID | None,
) -> None:
    items = await order_repo.list_items_for_order(session, order.id)
    now = utc_now()

    if to_status == OrderStatus.SHIPPED and from_status != OrderStatus.ON_HOLD.value:
        for item in items:
            if item.variant_id is not None:
                await commit_reserved_stock(
                    session,
                    item.variant_id,
                    item.quantity,
                    reference_type="order",
                    reference_id=order.id,
                    note=f"Order {order.order_number} shipped",
                    created_by=actor_id,
                )

    elif to_status == OrderStatus.CANCELLED:
        for item in items:
            if item.variant_id is not None:
                await release_stock(
                    session,
                    item.variant_id,
                    item.quantity,
                    reference_type="order",
                    reference_id=order.id,
                    note=f"Order {order.order_number} cancelled",
                    created_by=actor_id,
                )
        await release_coupon_usage(session, order_id=order.id)

    elif to_status == OrderStatus.RETURNED:
        for item in items:
            if item.variant_id is not None:
                await restock_or_return(
                    session,
                    item.variant_id,
                    item.quantity,
                    movement_type=StockMovementType.RETURN,
                    reference_type="order",
                    reference_id=order.id,
                    note=f"Order {order.order_number} returned",
                    created_by=actor_id,
                )
        await release_coupon_usage(session, order_id=order.id)

    elif to_status == OrderStatus.DELIVERED:
        payments = await list_by_order(session, order.id)
        for p in payments:
            if p.method == PaymentMethod.COD.value and p.status == PaymentStatus.PENDING.value:
                p.status = PaymentStatus.COLLECTED.value
                p.collected_at = now
                session.add(p)
        if order.payment_method == OrderPaymentMethod.COD_NO_ADVANCE.value or (
            order.advance_paid >= order.advance_required
        ):
            order.payment_status = OrderPaymentStatus.PAID.value
            order.cod_due = 0


async def transition_order_status(
    session: AsyncSession,
    order: Order,
    to_status: OrderStatus,
    *,
    actor_id: UUID | None,
    note: str | None = None,
    commit: bool = True,
) -> Order:
    """Validate transition, apply inventory/coupon/payment side effects, and record history."""
    from_status = order.status
    assert_valid_transition(from_status, to_status)

    await _apply_status_side_effects(
        session,
        order=order,
        from_status=from_status,
        to_status=to_status,
        actor_id=actor_id,
    )

    order.status = to_status.value
    order.updated_at = utc_now()
    session.add(order)

    await add_status_history(
        session,
        order_id=order.id,
        from_status=from_status,
        to_status=to_status.value,
        changed_by=actor_id,
        note=note,
    )
    await record_audit(
        session,
        actor_id=actor_id,
        action="order.status_changed",
        entity_type="order",
        entity_id=order.id,
        before={"status": from_status},
        after={"status": to_status.value, "note": note},
    )

    if commit:
        await session.commit()
        await session.refresh(order)
    else:
        await session.flush()
    return order


async def link_guest_orders_by_email(
    session: AsyncSession, *, user_id: UUID, verified_email: str
) -> int:
    """Link guest orders matching a verified email address."""
    count = await order_repo.link_guest_orders_to_user(
        session, user_id=user_id, verified_email=verified_email
    )
    if count > 0:
        await session.commit()
    return count


async def list_my_orders(
    session: AsyncSession, *, user_id: UUID, page: int = 1, page_size: int = 20
) -> Page[OrderSummaryRead]:
    rows, total = await order_repo.list_orders_for_user(
        session, user_id, offset=(page - 1) * page_size, limit=page_size
    )
    return Page.create(
        items=[OrderSummaryRead.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


async def get_my_order(
    session: AsyncSession, *, user_id: UUID, order_number: str
) -> OrderDetailRead:
    order = await order_repo.get_order_by_number(session, order_number)
    if order is None or order.user_id != user_id:
        raise OrderNotFoundError()
    return await build_order_detail(session, order)


async def cancel_my_order(
    session: AsyncSession,
    *,
    user_id: UUID,
    order_number: str,
    reason: str | None = None,
) -> OrderDetailRead:
    order = await order_repo.get_order_by_number(session, order_number)
    if order is None or order.user_id != user_id:
        raise OrderNotFoundError()
    if order.status != OrderStatus.PENDING.value:
        raise OrderCannotBeCancelledError()

    updated = await transition_order_status(
        session,
        order,
        OrderStatus.CANCELLED,
        actor_id=user_id,
        note=reason or "Cancelled by customer",
    )
    return await build_order_detail(session, updated)


async def list_admin_orders(
    session: AsyncSession,
    *,
    search: str | None = None,
    status: str | None = None,
    payment_status: str | None = None,
    source: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[OrderSummaryRead]:
    rows, total = await order_repo.list_admin_orders(
        session,
        search=search,
        status=status,
        payment_status=payment_status,
        source=source,
        created_from=created_from,
        created_to=created_to,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return Page.create(
        items=[OrderSummaryRead.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


async def get_admin_order(session: AsyncSession, order_id: UUID) -> OrderDetailRead:
    order = await order_repo.get_order_by_id(session, order_id)
    if order is None:
        raise OrderNotFoundError()
    return await build_order_detail(session, order)


async def create_manual_order(
    session: AsyncSession,
    *,
    actor_id: UUID,
    payload: AdminManualOrderCreateRequest,
) -> OrderDetailRead:
    """Create a manual order from phone, Facebook, or admin panel."""
    # Resolve snapshots & live prices
    line_items: list[tuple[Any, int, int]] = []
    subtotal = 0
    for req_item in payload.items:
        snapshot = await _catalog_service.get_variant_for_order(
            session, req_item.variant_id, lock=False
        )
        if snapshot is None:
            raise BadRequestError(
                "উল্লিখিত পণ্যের ভ্যারিয়েন্টটি পাওয়া যায়নি।",
                code="VARIANT_NOT_FOUND",
                details={"variant_id": str(req_item.variant_id)},
            )
        line_total = snapshot.unit_price * req_item.quantity
        subtotal += line_total
        line_items.append((snapshot, req_item.quantity, line_total))

    # Determine delivery charge
    from app.modules.checkout.service import resolve_shipping_zone_and_charge

    if payload.delivery_charge_override is not None:
        zone_id = payload.shipping_zone_id
        delivery_charge = payload.delivery_charge_override
    else:
        zone, delivery_charge = await resolve_shipping_zone_and_charge(
            session,
            zone_id=payload.shipping_zone_id,
            district=payload.shipping_address.district,
        )
        zone_id = zone.id if zone else None

    order_number = await generate_unique_order_number(session)

    # Validate bKash TrxID if supplied
    trx_id: str | None = None
    if payload.bkash_trx_id and payload.bkash_trx_id.strip():
        try:
            trx_id = normalize_bkash_trx_id(payload.bkash_trx_id)
        except ValueError as exc:
            raise BadRequestError(str(exc), code="INVALID_TRX_ID") from exc
        if await get_by_trx_id(session, trx_id) is not None:
            raise DuplicateTrxIdError()

    order = Order(
        order_number=order_number,
        user_id=None,
        customer_name=payload.customer_name.strip(),
        customer_phone=payload.customer_phone,
        customer_email=str(payload.customer_email).lower() if payload.customer_email else None,
        shipping_address=payload.shipping_address.model_dump(),
        shipping_zone_id=zone_id,
        subtotal=subtotal,
        discount_total=0,
        delivery_charge=delivery_charge,
        total=subtotal + delivery_charge,
        advance_required=0,
        advance_paid=0,
        cod_due=subtotal + delivery_charge,
        payment_method=payload.payment_method.value,
        payment_status=OrderPaymentStatus.UNPAID.value,
        status=OrderStatus.PENDING.value,
        source=payload.source,
        external_ref=payload.external_ref,
        customer_note=payload.customer_note,
        internal_note=payload.internal_note,
    )
    session.add(order)
    await session.flush()

    discount_total = 0
    if payload.coupon_code and payload.coupon_code.strip():
        coupon_items = [
            CouponLineItem(
                product_id=snap.product_id,
                line_total=lt,
            )
            for snap, _qty, lt in line_items
        ]
        calc, _usage = await consume_coupon_locked(
            session,
            code=payload.coupon_code,
            subtotal=subtotal,
            delivery_charge=delivery_charge,
            order_id=order.id,
            user_id=None,
            phone=payload.customer_phone,
            items=coupon_items,
        )
        order.coupon_id = calc.coupon_id
        order.coupon_code = calc.code
        discount_total = calc.discount_amount
        if calc.free_delivery:
            delivery_charge = 0

    total = max(0, subtotal - discount_total) + delivery_charge
    order.discount_total = discount_total
    order.delivery_charge = delivery_charge
    order.total = total

    # Reserve stock + snapshot items
    for snap, qty, line_total in line_items:
        await reserve_stock(
            session,
            snap.variant_id,
            qty,
            reference_type="order",
            reference_id=order.id,
            note=f"Manual order {order.order_number} ({payload.source})",
            created_by=actor_id,
        )
        session.add(
            OrderItem(
                order_id=order.id,
                product_id=snap.product_id,
                variant_id=snap.variant_id,
                product_name=snap.product_name,
                product_name_bn=snap.product_name_bn,
                variant_title=snap.variant_title,
                sku=snap.sku,
                image_url=snap.image_url,
                unit_price=snap.unit_price,
                quantity=qty,
                line_total=line_total,
            )
        )

    # Payment split
    if payload.payment_method == OrderPaymentMethod.COD_NO_ADVANCE or (
        delivery_charge == 0 and payload.payment_method == OrderPaymentMethod.COD_WITH_ADVANCE
    ):
        order.payment_method = OrderPaymentMethod.COD_NO_ADVANCE.value
        order.advance_required = 0
        order.cod_due = total
        order.payment_status = OrderPaymentStatus.UNPAID.value
        session.add(
            Payment(
                order_id=order.id,
                method=PaymentMethod.COD.value,
                purpose=PaymentPurpose.REMAINING_COD.value,
                amount=total,
                status=PaymentStatus.PENDING.value,
            )
        )
    elif payload.payment_method == OrderPaymentMethod.BKASH_FULL:
        order.advance_required = total
        order.cod_due = 0
        if trx_id:
            order.payment_status = OrderPaymentStatus.PENDING_VERIFICATION.value
            session.add(
                Payment(
                    order_id=order.id,
                    method=PaymentMethod.BKASH_MANUAL.value,
                    purpose=PaymentPurpose.FULL_ORDER.value,
                    amount=total,
                    status=PaymentStatus.PENDING_VERIFICATION.value,
                    bkash_sender_number=payload.bkash_sender_number,
                    bkash_trx_id=trx_id,
                )
            )
    else:
        order.advance_required = delivery_charge
        order.cod_due = max(0, total - delivery_charge)
        if trx_id:
            order.payment_status = OrderPaymentStatus.PENDING_VERIFICATION.value
            session.add(
                Payment(
                    order_id=order.id,
                    method=PaymentMethod.BKASH_MANUAL.value,
                    purpose=PaymentPurpose.DELIVERY_ADVANCE.value,
                    amount=delivery_charge,
                    status=PaymentStatus.PENDING_VERIFICATION.value,
                    bkash_sender_number=payload.bkash_sender_number,
                    bkash_trx_id=trx_id,
                )
            )
        if order.cod_due > 0:
            session.add(
                Payment(
                    order_id=order.id,
                    method=PaymentMethod.COD.value,
                    purpose=PaymentPurpose.REMAINING_COD.value,
                    amount=order.cod_due,
                    status=PaymentStatus.PENDING.value,
                )
            )

    session.add(order)
    await add_status_history(
        session,
        order_id=order.id,
        from_status=None,
        to_status=OrderStatus.PENDING.value,
        changed_by=actor_id,
        note=f"Manual order created ({payload.source})",
    )
    await record_audit(
        session,
        actor_id=actor_id,
        action="order.manual_created",
        entity_type="order",
        entity_id=order.id,
        after={"order_number": order.order_number, "source": order.source, "total": total},
    )
    await session.commit()
    await session.refresh(order)
    return await build_order_detail(session, order)


async def patch_admin_order(
    session: AsyncSession,
    *,
    actor_id: UUID,
    order_id: UUID,
    payload: AdminOrderPatchRequest,
) -> OrderDetailRead:
    order = await order_repo.get_order_by_id(session, order_id)
    if order is None:
        raise OrderNotFoundError()
    before = {"internal_note": order.internal_note, "external_ref": order.external_ref}
    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(order, k, v)
    order.updated_at = utc_now()
    session.add(order)
    await record_audit(
        session,
        actor_id=actor_id,
        action="order.updated",
        entity_type="order",
        entity_id=order.id,
        before=before,
        after=data,
    )
    await session.commit()
    await session.refresh(order)
    return await build_order_detail(session, order)


async def log_contact_attempt(
    session: AsyncSession,
    *,
    actor_id: UUID,
    order_id: UUID,
    note: str,
) -> OrderDetailRead:
    """Increment contact_attempts & append call/WhatsApp note for unverified bKash follow-up."""
    order = await order_repo.get_order_by_id(session, order_id)
    if order is None:
        raise OrderNotFoundError()
    now = utc_now()
    order.contact_attempts += 1
    order.last_contacted_at = now
    stamp = now.strftime("%Y-%m-%d %H:%M UTC")
    entry = f"[{stamp} — Contact #{order.contact_attempts}] {note.strip()}"
    order.internal_note = (
        f"{order.internal_note}\n{entry}".strip() if order.internal_note else entry
    )
    order.updated_at = now
    session.add(order)
    await record_audit(
        session,
        actor_id=actor_id,
        action="order.contact_logged",
        entity_type="order",
        entity_id=order.id,
        after={"contact_attempts": order.contact_attempts, "note": note.strip()},
    )
    await session.commit()
    await session.refresh(order)
    return await build_order_detail(session, order)


async def bulk_update_order_status(
    session: AsyncSession,
    *,
    actor_id: UUID,
    payload: AdminBulkStatusRequest,
) -> AdminBulkStatusResponse:
    updated: list[UUID] = []
    failed: list[dict[str, str]] = []
    for oid in payload.order_ids:
        order = await order_repo.get_order_by_id(session, oid)
        if order is None:
            failed.append({"order_id": str(oid), "reason": "ORDER_NOT_FOUND"})
            continue
        try:
            await transition_order_status(
                session,
                order,
                payload.status,
                actor_id=actor_id,
                note=payload.note,
                commit=True,
            )
            updated.append(oid)
        except Exception as exc:
            await session.rollback()
            failed.append({"order_id": str(oid), "reason": str(exc)})
    return AdminBulkStatusResponse(updated=updated, failed=failed)


async def export_orders_csv(
    session: AsyncSession,
    *,
    status: str | None = None,
    payment_status: str | None = None,
    source: str | None = None,
) -> str:
    rows, _total = await order_repo.list_admin_orders(
        session,
        status=status,
        payment_status=payment_status,
        source=source,
        offset=0,
        limit=5000,
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "order_number",
            "created_at",
            "customer_name",
            "customer_phone",
            "source",
            "status",
            "payment_method",
            "payment_status",
            "subtotal_bdt",
            "discount_bdt",
            "delivery_charge_bdt",
            "total_bdt",
            "advance_paid_bdt",
            "cod_due_bdt",
        ]
    )
    for o in rows:
        writer.writerow(
            [
                o.order_number,
                o.created_at.isoformat(),
                o.customer_name,
                o.customer_phone,
                o.source,
                o.status,
                o.payment_method,
                o.payment_status,
                f"{o.subtotal / 100:.2f}",
                f"{o.discount_total / 100:.2f}",
                f"{o.delivery_charge / 100:.2f}",
                f"{o.total / 100:.2f}",
                f"{o.advance_paid / 100:.2f}",
                f"{o.cod_due / 100:.2f}",
            ]
        )
    return buf.getvalue()


def build_invoice_payload(order: Order, items: Sequence[OrderItem]) -> dict[str, Any]:
    return {
        "brand": "Iona (আয়না)",
        "origin": "Netrokona, Bangladesh",
        "order_number": order.order_number,
        "date": order.created_at.isoformat(),
        "customer": {
            "name": order.customer_name,
            "phone": order.customer_phone,
            "email": order.customer_email,
            "address": order.shipping_address,
        },
        "items": [
            {
                "name": i.product_name,
                "name_bn": i.product_name_bn,
                "variant": i.variant_title,
                "sku": i.sku,
                "unit_price": i.unit_price,
                "quantity": i.quantity,
                "line_total": i.line_total,
            }
            for i in items
        ],
        "totals": {
            "subtotal": order.subtotal,
            "discount_total": order.discount_total,
            "delivery_charge": order.delivery_charge,
            "total": order.total,
            "advance_paid": order.advance_paid,
            "cod_due": order.cod_due,
        },
        "payment_method": order.payment_method,
        "payment_status": order.payment_status,
    }


def render_invoice_html(order: Order, items: Sequence[OrderItem]) -> str:
    rows_html = "".join(
        f"<tr><td>{html.escape(i.product_name)}"
        f"{f' ({html.escape(i.variant_title)})' if i.variant_title else ''}</td>"
        f"<td>{html.escape(i.sku)}</td>"
        f"<td>{i.quantity}</td>"
        f"<td>৳{i.unit_price / 100:.2f}</td>"
        f"<td>৳{i.line_total / 100:.2f}</td></tr>"
        for i in items
    )
    return (
        "<!doctype html><html lang='bn'><head><meta charset='utf-8'>"
        f"<title>Invoice {html.escape(order.order_number)}</title></head>"
        "<body><h1>Iona — ইনভয়েস</h1>"
        f"<p><strong>Order:</strong> {html.escape(order.order_number)} | "
        f"<strong>Customer:</strong> {html.escape(order.customer_name)} "
        f"({html.escape(order.customer_phone)})</p>"
        "<table border='1' cellspacing='0' cellpadding='6'>"
        "<thead><tr><th>পণ্য</th><th>SKU</th><th>পরিমাণ</th><th>একক মূল্য</th><th>মোট</th></tr></thead>"
        f"<tbody>{rows_html}</tbody></table>"
        f"<p>Subtotal: ৳{order.subtotal / 100:.2f} | "
        f"Discount: ৳{order.discount_total / 100:.2f} | "
        f"Delivery: ৳{order.delivery_charge / 100:.2f} | "
        f"<strong>Total: ৳{order.total / 100:.2f}</strong></p>"
        f"<p>Advance Paid: ৳{order.advance_paid / 100:.2f} | "
        f"COD Due: ৳{order.cod_due / 100:.2f}</p>"
        "</body></html>"
    )
