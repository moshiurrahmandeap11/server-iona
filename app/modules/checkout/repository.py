"""Database repository for shipping zones."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.checkout.models import ShippingZone


async def list_zones(
    session: AsyncSession, *, active_only: bool = True
) -> list[ShippingZone]:
    stmt = select(ShippingZone)
    if active_only:
        stmt = stmt.where(col(ShippingZone.is_active).is_(True))
    stmt = stmt.order_by(col(ShippingZone.sort_order).asc(), col(ShippingZone.charge).asc())
    return list((await session.execute(stmt)).scalars().all())


async def get_zone_by_id(session: AsyncSession, zone_id: UUID) -> ShippingZone | None:
    stmt = select(ShippingZone).where(col(ShippingZone.id) == zone_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_zone_by_name(session: AsyncSession, name: str) -> ShippingZone | None:
    stmt = select(ShippingZone).where(col(ShippingZone.name) == name.strip())
    return (await session.execute(stmt)).scalar_one_or_none()
