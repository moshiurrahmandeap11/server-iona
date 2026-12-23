"""Repository for wishlist_items."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.wishlist.models import WishlistItem


class WishlistRepository:
    """Data access layer for `wishlist_items`, strictly scoped by `user_id`."""

    async def list_by_user(
        self,
        session: AsyncSession,
        user_id: uuid.UUID,
    ) -> list[WishlistItem]:
        stmt = (
            select(WishlistItem)
            .where(col(WishlistItem.user_id) == user_id)
            .order_by(col(WishlistItem.created_at).desc())
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_user_and_product(
        self,
        session: AsyncSession,
        user_id: uuid.UUID,
        product_id: uuid.UUID,
    ) -> WishlistItem | None:
        stmt = select(WishlistItem).where(
            col(WishlistItem.user_id) == user_id,
            col(WishlistItem.product_id) == product_id,
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def add(self, session: AsyncSession, item: WishlistItem) -> WishlistItem:
        session.add(item)
        await session.flush()
        return item

    async def delete(self, session: AsyncSession, item: WishlistItem) -> None:
        await session.delete(item)
        await session.flush()
