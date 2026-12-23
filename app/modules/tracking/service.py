"""Order tracking service assembling Bengali timeline from order history & shipments."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.orders import repository as order_repo
from app.modules.orders.models import Order
from app.modules.shipping import repository as ship_repo
from app.modules.tracking.exceptions import TrackingOrderNotFoundError
from app.modules.tracking.schemas import (
    CustomerTrackingResponse,
    PublicTrackingResponse,
    TrackingShipmentSummary,
    TrackingTimelineItem,
)
from app.shared.phone import mask_phone

_ORDER_STATUS_BN: dict[str, str] = {
    "pending": "অর্ডারটি গ্রহণ করা হয়েছে এবং যাচাইয়ের অপেক্ষায় আছে।",
    "confirmed": "আপনার অর্ডারটি নিশ্চিত করা হয়েছে।",
    "processing": "আপনার পণ্যটি প্যাকিং ও প্রস্তুতির পর্যায়ে আছে।",
    "shipped": "পণ্যটি কুরিয়ারে পাঠানো হয়েছে।",
    "on_hold": "ডেলিভারি সাময়িকভাবে স্থগিত আছে।",
    "delivered": "অর্ডারটি সফলভাবে ডেলিভারি করা হয়েছে।",
    "partial_delivered": "অর্ডারটি আংশিকভাবে ডেলিভারি করা হয়েছে।",
    "returned": "পণ্যটি রিটার্ন করা হয়েছে।",
    "cancelled": "অর্ডারটি বাতিল করা হয়েছে।",
}

_SHIPMENT_STATUS_BN: dict[str, str] = {
    "ready": "শিপমেন্টের জন্য প্রস্তুত।",
    "in_transit": "কুরিয়ারে পরিবহনাধীন।",
    "on_hold": "কুরিয়ার হোল্ডে আছে।",
    "delivered": "কুরিয়ার কর্তৃক ডেলিভারি সম্পন্ন।",
    "partial_delivered": "কুরিয়ার কর্তৃক আংশিক ডেলিভারি।",
    "returned": "কুরিয়ার থেকে রিটার্ন এসেছে।",
}


async def _build_tracking_parts(
    session: AsyncSession, order: Order
) -> tuple[TrackingShipmentSummary | None, list[TrackingTimelineItem]]:
    history = await order_repo.list_status_history(session, order.id)
    timeline: list[TrackingTimelineItem] = [
        TrackingTimelineItem(
            source="order",
            status=h.to_status,
            message_bn=_ORDER_STATUS_BN.get(h.to_status, h.to_status),
            note=h.note,
            occurred_at=h.created_at,
        )
        for h in history
    ]

    shipment_summary: TrackingShipmentSummary | None = None
    shipment = await ship_repo.get_shipment_by_order(session, order.id)
    if shipment is not None:
        shipment_summary = TrackingShipmentSummary(
            courier_name=shipment.courier_name,
            tracking_code=shipment.tracking_code,
            tracking_url=shipment.tracking_url,
            status=shipment.status,
            shipped_at=shipment.shipped_at,
            delivered_at=shipment.delivered_at,
        )
        events = await ship_repo.list_events_for_shipment(session, shipment.id)
        for ev in events:
            timeline.append(
                TrackingTimelineItem(
                    source="shipment",
                    status=ev.status,
                    message_bn=ev.message or _SHIPMENT_STATUS_BN.get(ev.status, ev.status),
                    note=None,
                    occurred_at=ev.occurred_at,
                )
            )

    timeline.sort(key=lambda item: item.occurred_at)
    return shipment_summary, timeline


async def track_public(
    session: AsyncSession, *, order_number: str, phone: str
) -> PublicTrackingResponse:
    """Public lookup requiring BOTH matching order_number AND normalized phone."""
    order = await order_repo.get_order_by_number(session, order_number)
    if order is None or order.customer_phone != phone:
        raise TrackingOrderNotFoundError()

    shipment_summary, timeline = await _build_tracking_parts(session, order)
    district = (
        str(order.shipping_address.get("district"))
        if isinstance(order.shipping_address, dict) and order.shipping_address.get("district")
        else None
    )
    return PublicTrackingResponse(
        order_number=order.order_number,
        status=order.status,
        payment_method=order.payment_method,
        payment_status=order.payment_status,
        customer_phone_masked=mask_phone(order.customer_phone),
        district=district,
        total=order.total,
        advance_paid=order.advance_paid,
        cod_due=order.cod_due,
        shipment=shipment_summary,
        timeline=timeline,
        created_at=order.created_at,
    )


async def track_for_owner(
    session: AsyncSession, *, user_id: UUID, order_number: str
) -> CustomerTrackingResponse:
    order = await order_repo.get_order_by_number(session, order_number)
    if order is None or order.user_id != user_id:
        raise TrackingOrderNotFoundError()

    shipment_summary, timeline = await _build_tracking_parts(session, order)
    district = (
        str(order.shipping_address.get("district"))
        if isinstance(order.shipping_address, dict) and order.shipping_address.get("district")
        else None
    )
    return CustomerTrackingResponse(
        order_number=order.order_number,
        status=order.status,
        payment_method=order.payment_method,
        payment_status=order.payment_status,
        customer_phone_masked=mask_phone(order.customer_phone),
        customer_name=order.customer_name,
        customer_phone=order.customer_phone,
        shipping_address=order.shipping_address,
        district=district,
        total=order.total,
        advance_paid=order.advance_paid,
        cod_due=order.cod_due,
        shipment=shipment_summary,
        timeline=timeline,
        created_at=order.created_at,
    )
