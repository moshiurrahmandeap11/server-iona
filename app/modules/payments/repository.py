"""Database repository for payments."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.orders.models import Order
from app.modules.payments.enums import PaymentMethod, PaymentStatus
from app.modules.payments.models import Payment


async def get_by_id(session: AsyncSession, payment_id: UUID) -> Payment | None:
    stmt = select(Payment).where(col(Payment.id) == payment_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_by_trx_id(
    session: AsyncSession, trx_id: str, *, exclude_id: UUID | None = None
) -> Payment | None:
    stmt = select(Payment).where(col(Payment.bkash_trx_id) == trx_id.strip().upper())
    if exclude_id is not None:
        stmt = stmt.where(col(Payment.id) != exclude_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_by_order(session: AsyncSession, order_id: UUID) -> list[Payment]:
    stmt = (
        select(Payment)
        .where(col(Payment.order_id) == order_id)
        .order_by(col(Payment.created_at).asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_payments(
    session: AsyncSession,
    *,
    status: str | None = None,
    method: str | None = None,
    order_id: UUID | None = None,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[Payment], int]:
    stmt = select(Payment)
    count_stmt = select(func.count(col(Payment.id))).select_from(Payment)

    if status:
        stmt = stmt.where(col(Payment.status) == status)
        count_stmt = count_stmt.where(col(Payment.status) == status)
    if method:
        stmt = stmt.where(col(Payment.method) == method)
        count_stmt = count_stmt.where(col(Payment.method) == method)
    if order_id:
        stmt = stmt.where(col(Payment.order_id) == order_id)
        count_stmt = count_stmt.where(col(Payment.order_id) == order_id)

    total = int((await session.execute(count_stmt)).scalar_one() or 0)
    stmt = stmt.order_by(col(Payment.created_at).desc()).offset(offset).limit(limit)
    rows = list((await session.execute(stmt)).scalars().all())
    return rows, total


async def list_pending_verifications(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[tuple[Payment, Order]], int]:
    base_cond = (
        col(Payment.method) == PaymentMethod.BKASH_MANUAL.value,
        col(Payment.status) == PaymentStatus.PENDING_VERIFICATION.value,
    )
    count_stmt = select(func.count(col(Payment.id))).select_from(Payment).where(*base_cond)
    total = int((await session.execute(count_stmt)).scalar_one() or 0)

    stmt = (
        select(Payment, Order)
        .join(Order, col(Order.id) == col(Payment.order_id))
        .where(*base_cond)
        .order_by(col(Payment.created_at).asc())
        .offset(offset)
        .limit(limit)
    )
    rows = list((await session.execute(stmt)).all())
    return [(row[0], row[1]) for row in rows], total


async def get_latest_bkash_for_order(session: AsyncSession, order_id: UUID) -> Payment | None:
    stmt = (
        select(Payment)
        .where(
            col(Payment.order_id) == order_id,
            col(Payment.method) == PaymentMethod.BKASH_MANUAL.value,
        )
        .order_by(col(Payment.created_at).desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()
