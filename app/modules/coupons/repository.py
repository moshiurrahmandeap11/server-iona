"""Repository for coupons and coupon_usages."""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.coupons.models import Coupon, CouponUsage


class CouponRepository:
    """Data access layer for `coupons` and `coupon_usages`."""

    async def get_by_id(self, session: AsyncSession, coupon_id: uuid.UUID) -> Coupon | None:
        return await session.get(Coupon, coupon_id)

    async def get_by_id_for_update(
        self,
        session: AsyncSession,
        coupon_id: uuid.UUID,
    ) -> Coupon | None:
        stmt = select(Coupon).where(col(Coupon.id) == coupon_id).with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_code(self, session: AsyncSession, code: str) -> Coupon | None:
        stmt = select(Coupon).where(col(Coupon.code) == code.strip().upper())
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_code_for_update(self, session: AsyncSession, code: str) -> Coupon | None:
        stmt = (
            select(Coupon)
            .where(col(Coupon.code) == code.strip().upper())
            .with_for_update()
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_coupons(
        self,
        session: AsyncSession,
        *,
        is_active: bool | None = None,
        search: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[Coupon], int]:
        conditions = []
        if is_active is not None:
            conditions.append(col(Coupon.is_active) == is_active)
        if search:
            pattern = f"%{search.strip()}%"
            conditions.append(
                or_(
                    col(Coupon.code).ilike(pattern),
                    col(Coupon.title).ilike(pattern),
                    col(Coupon.title_bn).ilike(pattern),
                )
            )

        count_stmt = select(func.count()).select_from(Coupon)
        data_stmt = select(Coupon).order_by(col(Coupon.created_at).desc())
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            data_stmt = data_stmt.where(*conditions)

        total = int((await session.execute(count_stmt)).scalar_one())
        rows = list((await session.execute(data_stmt.offset(offset).limit(limit))).scalars().all())
        return rows, total

    async def create(self, session: AsyncSession, coupon: Coupon) -> Coupon:
        session.add(coupon)
        await session.flush()
        return coupon

    async def update(self, session: AsyncSession, coupon: Coupon) -> Coupon:
        session.add(coupon)
        await session.flush()
        return coupon

    async def delete(self, session: AsyncSession, coupon: Coupon) -> None:
        await session.delete(coupon)
        await session.flush()

    async def count_user_usages(
        self,
        session: AsyncSession,
        coupon_id: uuid.UUID,
        *,
        user_id: uuid.UUID | None = None,
        phone: str | None = None,
    ) -> int:
        match_clauses = []
        if user_id is not None:
            match_clauses.append(col(CouponUsage.user_id) == user_id)
        if phone:
            match_clauses.append(col(CouponUsage.customer_phone) == phone)
        if not match_clauses:
            return 0

        stmt = (
            select(func.count())
            .select_from(CouponUsage)
            .where(col(CouponUsage.coupon_id) == coupon_id, or_(*match_clauses))
        )
        return int((await session.execute(stmt)).scalar_one())

    async def create_usage(self, session: AsyncSession, usage: CouponUsage) -> CouponUsage:
        session.add(usage)
        await session.flush()
        return usage

    async def list_usages_by_order(
        self,
        session: AsyncSession,
        order_id: uuid.UUID,
    ) -> list[CouponUsage]:
        stmt = select(CouponUsage).where(col(CouponUsage.order_id) == order_id)
        return list((await session.execute(stmt)).scalars().all())

    async def delete_usage(self, session: AsyncSession, usage: CouponUsage) -> None:
        await session.delete(usage)
        await session.flush()

    async def list_usages(
        self,
        session: AsyncSession,
        coupon_id: uuid.UUID,
        *,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[CouponUsage], int]:
        count_stmt = (
            select(func.count())
            .select_from(CouponUsage)
            .where(col(CouponUsage.coupon_id) == coupon_id)
        )
        data_stmt = (
            select(CouponUsage)
            .where(col(CouponUsage.coupon_id) == coupon_id)
            .order_by(col(CouponUsage.used_at).desc())
            .offset(offset)
            .limit(limit)
        )
        total = int((await session.execute(count_stmt)).scalar_one())
        rows = list((await session.execute(data_stmt)).scalars().all())
        return rows, total
