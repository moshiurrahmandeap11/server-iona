"""Database repository for manual courier shipments and events."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.shipping.models import Shipment, ShipmentEvent


async def get_shipment_by_id(session: AsyncSession, shipment_id: UUID) -> Shipment | None:
    stmt = select(Shipment).where(col(Shipment.id) == shipment_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_shipment_by_order(session: AsyncSession, order_id: UUID) -> Shipment | None:
    stmt = (
        select(Shipment)
        .where(col(Shipment.order_id) == order_id)
        .order_by(col(Shipment.created_at).desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_shipments(
    session: AsyncSession,
    *,
    status: str | None = None,
    courier_name: str | None = None,
    order_id: UUID | None = None,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[Shipment], int]:
    stmt = select(Shipment)
    count_stmt = select(func.count(col(Shipment.id))).select_from(Shipment)

    if status:
        stmt = stmt.where(col(Shipment.status) == status)
        count_stmt = count_stmt.where(col(Shipment.status) == status)
    if courier_name:
        stmt = stmt.where(col(Shipment.courier_name).ilike(f"%{courier_name.strip()}%"))
        count_stmt = count_stmt.where(
            col(Shipment.courier_name).ilike(f"%{courier_name.strip()}%")
        )
    if order_id:
        stmt = stmt.where(col(Shipment.order_id) == order_id)
        count_stmt = count_stmt.where(col(Shipment.order_id) == order_id)

    total = int((await session.execute(count_stmt)).scalar_one() or 0)
    stmt = stmt.order_by(col(Shipment.created_at).desc()).offset(offset).limit(limit)
    rows = list((await session.execute(stmt)).scalars().all())
    return rows, total


async def list_events_for_shipment(
    session: AsyncSession, shipment_id: UUID
) -> list[ShipmentEvent]:
    stmt = (
        select(ShipmentEvent)
        .where(col(ShipmentEvent.shipment_id) == shipment_id)
        .order_by(col(ShipmentEvent.occurred_at).asc(), col(ShipmentEvent.created_at).asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_events_for_shipments(
    session: AsyncSession, shipment_ids: Sequence[UUID]
) -> dict[UUID, list[ShipmentEvent]]:
    if not shipment_ids:
        return {}
    stmt = (
        select(ShipmentEvent)
        .where(col(ShipmentEvent.shipment_id).in_(list(shipment_ids)))
        .order_by(col(ShipmentEvent.occurred_at).asc(), col(ShipmentEvent.created_at).asc())
    )
    rows = list((await session.execute(stmt)).scalars().all())
    mapping: dict[UUID, list[ShipmentEvent]] = {sid: [] for sid in shipment_ids}
    for row in rows:
        mapping.setdefault(row.shipment_id, []).append(row)
    return mapping
