"""Manual courier shipping service (courier-agnostic, no Steadfast API)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.service import record_audit
from app.modules.orders import repository as order_repo
from app.modules.orders import service as order_service
from app.modules.orders.enums import OrderStatus
from app.modules.orders.exceptions import OrderNotFoundError
from app.modules.shipping import repository as ship_repo
from app.modules.shipping.enums import ShipmentStatus
from app.modules.shipping.exceptions import ShipmentAlreadyExistsError, ShipmentNotFoundError
from app.modules.shipping.models import Shipment, ShipmentEvent
from app.modules.shipping.schemas import (
    ShipmentEventCreateRequest,
    ShipmentEventRead,
    ShipmentRead,
    ShipmentUpdateRequest,
    ShipOrderRequest,
)
from app.shared.base_model import utc_now
from app.shared.pagination import Page


async def _to_shipment_read(
    session: AsyncSession,
    shipment: Shipment,
    *,
    events: list[ShipmentEvent] | None = None,
) -> ShipmentRead:
    if events is None:
        events = await ship_repo.list_events_for_shipment(session, shipment.id)
    return ShipmentRead(
        id=shipment.id,
        order_id=shipment.order_id,
        courier_name=shipment.courier_name,
        tracking_code=shipment.tracking_code,
        tracking_url=shipment.tracking_url,
        cod_amount=shipment.cod_amount,
        delivery_fee=shipment.delivery_fee,
        status=shipment.status,
        shipped_at=shipment.shipped_at,
        delivered_at=shipment.delivered_at,
        note=shipment.note,
        created_by=shipment.created_by,
        events=[ShipmentEventRead.model_validate(e) for e in events],
        created_at=shipment.created_at,
        updated_at=shipment.updated_at,
    )


async def ship_order(
    session: AsyncSession,
    *,
    actor_id: UUID,
    order_id: UUID,
    payload: ShipOrderRequest,
) -> ShipmentRead:
    order = await order_repo.get_order_by_id(session, order_id)
    if order is None:
        raise OrderNotFoundError()

    existing = await ship_repo.get_shipment_by_order(session, order.id)
    if existing is not None:
        raise ShipmentAlreadyExistsError()

    # Enforce strict order state machine (processing -> shipped)
    await order_service.transition_order_status(
        session,
        order,
        OrderStatus.SHIPPED,
        actor_id=actor_id,
        note=f"Shipped via {payload.courier_name}"
        + (f" (Tracking: {payload.tracking_code})" if payload.tracking_code else ""),
        commit=False,
    )

    now = utc_now()
    cod_amount = payload.cod_amount if payload.cod_amount is not None else order.cod_due
    shipment = Shipment(
        order_id=order.id,
        courier_name=payload.courier_name.strip(),
        tracking_code=payload.tracking_code.strip() if payload.tracking_code else None,
        tracking_url=payload.tracking_url.strip() if payload.tracking_url else None,
        cod_amount=cod_amount,
        delivery_fee=payload.delivery_fee,
        status=ShipmentStatus.IN_TRANSIT.value,
        shipped_at=now,
        note=payload.note.strip() if payload.note else None,
        created_by=actor_id,
    )
    session.add(shipment)
    await session.flush()

    event = ShipmentEvent(
        shipment_id=shipment.id,
        status=ShipmentStatus.IN_TRANSIT.value,
        message=f"প্যাকেজটি {shipment.courier_name} কুরিয়ারে হস্তান্তর করা হয়েছে।",
        source="manual",
        occurred_at=now,
        created_by=actor_id,
    )
    session.add(event)
    await record_audit(
        session,
        actor_id=actor_id,
        action="shipment.created",
        entity_type="shipment",
        entity_id=shipment.id,
        after={
            "order_id": str(order.id),
            "courier_name": shipment.courier_name,
            "tracking_code": shipment.tracking_code,
        },
    )
    await session.commit()
    await session.refresh(shipment)
    await session.refresh(event)
    return await _to_shipment_read(session, shipment, events=[event])


async def list_admin_shipments(
    session: AsyncSession,
    *,
    status: str | None = None,
    courier_name: str | None = None,
    order_id: UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[ShipmentRead]:
    rows, total = await ship_repo.list_shipments(
        session,
        status=status,
        courier_name=courier_name,
        order_id=order_id,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    events_map = await ship_repo.list_events_for_shipments(session, [r.id for r in rows])
    items = [
        await _to_shipment_read(session, row, events=events_map.get(row.id, []))
        for row in rows
    ]
    return Page.create(items=items, total=total, page=page, page_size=page_size)


async def update_shipment(
    session: AsyncSession,
    *,
    actor_id: UUID,
    shipment_id: UUID,
    payload: ShipmentUpdateRequest,
) -> ShipmentRead:
    shipment = await ship_repo.get_shipment_by_id(session, shipment_id)
    if shipment is None:
        raise ShipmentNotFoundError()

    data = payload.model_dump(exclude_unset=True)
    now = utc_now()
    for key, value in data.items():
        if key == "status" and value is not None:
            shipment.status = value.value
            if value == ShipmentStatus.DELIVERED and shipment.delivered_at is None:
                shipment.delivered_at = now
        elif isinstance(value, str):
            setattr(shipment, key, value.strip() or None)
        else:
            setattr(shipment, key, value)

    shipment.updated_at = now
    session.add(shipment)
    await record_audit(
        session,
        actor_id=actor_id,
        action="shipment.updated",
        entity_type="shipment",
        entity_id=shipment.id,
        after={k: str(v) if v is not None else None for k, v in data.items()},
    )
    await session.commit()
    await session.refresh(shipment)
    return await _to_shipment_read(session, shipment)


async def add_shipment_event(
    session: AsyncSession,
    *,
    actor_id: UUID,
    shipment_id: UUID,
    payload: ShipmentEventCreateRequest,
) -> ShipmentRead:
    shipment = await ship_repo.get_shipment_by_id(session, shipment_id)
    if shipment is None:
        raise ShipmentNotFoundError()

    now = utc_now()
    event = ShipmentEvent(
        shipment_id=shipment.id,
        status=payload.status.value,
        message=payload.message.strip(),
        source="manual",
        occurred_at=payload.occurred_at or now,
        created_by=actor_id,
    )
    session.add(event)

    shipment.status = payload.status.value
    if payload.status == ShipmentStatus.DELIVERED and shipment.delivered_at is None:
        shipment.delivered_at = event.occurred_at
    shipment.updated_at = now
    session.add(shipment)

    await session.commit()
    await session.refresh(shipment)
    return await _to_shipment_read(session, shipment)
