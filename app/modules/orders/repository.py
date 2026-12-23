"""Database repository for orders, order items, and status history."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.orders.models import Order, OrderItem, OrderStatusHistory


async def get_order_by_id(session: AsyncSession, order_id: UUID) -> Order | None:
    stmt = select(Order).where(col(Order.id) == order_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_order_by_number(session: AsyncSession, order_number: str) -> Order | None:
    stmt = select(Order).where(col(Order.order_number) == order_number.strip().upper())
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_order_by_idempotency_key(
    session: AsyncSession, idempotency_key: str
) -> Order | None:
    stmt = select(Order).where(col(Order.idempotency_key) == idempotency_key.strip())
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_orders_for_user(
    session: AsyncSession,
    user_id: UUID,
    *,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[Order], int]:
    count_stmt = (
        select(func.count(col(Order.id)))
        .select_from(Order)
        .where(col(Order.user_id) == user_id)
    )
    total = int((await session.execute(count_stmt)).scalar_one() or 0)
    stmt = (
        select(Order)
        .where(col(Order.user_id) == user_id)
        .order_by(col(Order.created_at).desc())
        .offset(offset)
        .limit(limit)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    return rows, total


async def list_admin_orders(
    session: AsyncSession,
    *,
    search: str | None = None,
    status: str | None = None,
    payment_status: str | None = None,
    source: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[Order], int]:
    filters: list[Any] = []
    if status:
        filters.append(col(Order.status) == status)
    if payment_status:
        filters.append(col(Order.payment_status) == payment_status)
    if source:
        filters.append(col(Order.source) == source)
    if created_from is not None:
        filters.append(col(Order.created_at) >= created_from)
    if created_to is not None:
        filters.append(col(Order.created_at) <= created_to)
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        filters.append(
            or_(
                col(Order.order_number).ilike(pattern),
                col(Order.customer_name).ilike(pattern),
                col(Order.customer_phone).ilike(pattern),
                col(Order.customer_email).ilike(pattern),
            )
        )

    stmt = select(Order).where(*filters)
    count_stmt = select(func.count(col(Order.id))).select_from(Order).where(*filters)

    total = int((await session.execute(count_stmt)).scalar_one() or 0)
    stmt = stmt.order_by(col(Order.created_at).desc()).offset(offset).limit(limit)
    rows = list((await session.execute(stmt)).scalars().all())
    return rows, total


async def list_items_for_order(session: AsyncSession, order_id: UUID) -> list[OrderItem]:
    stmt = (
        select(OrderItem)
        .where(col(OrderItem.order_id) == order_id)
        .order_by(col(OrderItem.created_at).asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_items_for_orders(
    session: AsyncSession, order_ids: Sequence[UUID]
) -> dict[UUID, list[OrderItem]]:
    if not order_ids:
        return {}
    stmt = select(OrderItem).where(col(OrderItem.order_id).in_(list(order_ids)))
    rows = list((await session.execute(stmt)).scalars().all())
    mapping: dict[UUID, list[OrderItem]] = {oid: [] for oid in order_ids}
    for row in rows:
        mapping.setdefault(row.order_id, []).append(row)
    return mapping


async def list_status_history(
    session: AsyncSession, order_id: UUID
) -> list[OrderStatusHistory]:
    stmt = (
        select(OrderStatusHistory)
        .where(col(OrderStatusHistory.order_id) == order_id)
        .order_by(col(OrderStatusHistory.created_at).asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def link_guest_orders_to_user(
    session: AsyncSession, *, user_id: UUID, verified_email: str
) -> int:
    """Link guest orders matching a verified email (never by unverified phone)."""
    normalized = verified_email.strip().lower()
    stmt = select(Order).where(
        Order.user_id.is_(None),  # type: ignore[union-attr]
        func.lower(col(Order.customer_email)) == normalized,
    )
    rows = list((await session.execute(stmt)).scalars().all())
    for order in rows:
        order.user_id = user_id
        session.add(order)
    if rows:
        await session.flush()
    return len(rows)
