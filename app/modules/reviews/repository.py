"""Async database repository for product reviews."""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.reviews.models import ProductReview
from app.shared.enums import ReviewStatus


class ReviewRepository:
    """Async SQLAlchemy repository for `product_reviews`."""

    async def get_active_product_id_by_slug(
        self, session: AsyncSession, slug: str
    ) -> uuid.UUID | None:
        stmt = sa.text(
            "SELECT id FROM products "
            "WHERE slug = :slug AND deleted_at IS NULL AND status = 'active' "
            "LIMIT 1"
        )
        row = (await session.execute(stmt, {"slug": slug})).first()
        return row[0] if row is not None else None

    async def find_verified_order_item(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        product_id: uuid.UUID,
    ) -> tuple[uuid.UUID, uuid.UUID] | None:
        """Check whether user has a delivered unreviewed order item for `product_id`."""
        stmt = sa.text(
            "SELECT oi.order_id, oi.id "
            "FROM order_items oi "
            "JOIN orders o ON o.id = oi.order_id "
            "LEFT JOIN product_variants pv ON pv.id = oi.variant_id "
            "WHERE o.user_id = :user_id "
            "  AND o.status = 'delivered' "
            "  AND COALESCE(oi.product_id, pv.product_id) = :product_id "
            "  AND NOT EXISTS ("
            "      SELECT 1 FROM product_reviews pr WHERE pr.order_item_id = oi.id"
            "  ) "
            "ORDER BY o.created_at DESC "
            "LIMIT 1"
        )
        row = (
            await session.execute(stmt, {"user_id": user_id, "product_id": product_id})
        ).first()
        if row is None:
            return None
        return row[0], row[1]

    async def has_existing_unlinked_review(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        product_id: uuid.UUID,
    ) -> bool:
        stmt = (
            sa.select(col(ProductReview.id))
            .where(
                col(ProductReview.user_id) == user_id,
                col(ProductReview.product_id) == product_id,
            )
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none() is not None

    async def create(self, session: AsyncSession, review: ProductReview) -> ProductReview:
        session.add(review)
        await session.flush()
        await session.refresh(review)
        return review

    async def get_by_id(
        self, session: AsyncSession, review_id: uuid.UUID
    ) -> ProductReview | None:
        return await session.get(ProductReview, review_id)

    async def delete(self, session: AsyncSession, review: ProductReview) -> None:
        await session.delete(review)
        await session.flush()

    async def list_public_for_product(
        self,
        session: AsyncSession,
        *,
        product_id: uuid.UUID,
        rating: int | None = None,
        verified_only: bool = False,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[ProductReview], int]:
        conditions: list[sa.ColumnElement[bool]] = [
            col(ProductReview.product_id) == product_id,
            col(ProductReview.status) == ReviewStatus.APPROVED.value,
        ]
        if rating is not None:
            conditions.append(col(ProductReview.rating) == rating)
        if verified_only:
            conditions.append(col(ProductReview.is_verified_purchase).is_(True))

        count_stmt = sa.select(sa.func.count()).select_from(ProductReview).where(*conditions)
        total = int((await session.execute(count_stmt)).scalar_one())

        items_stmt = (
            sa.select(ProductReview)
            .where(*conditions)
            .order_by(
                col(ProductReview.is_verified_purchase).desc(),
                col(ProductReview.helpful_count).desc(),
                col(ProductReview.created_at).desc(),
            )
            .offset(offset)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total

    async def get_rating_breakdown(
        self, session: AsyncSession, product_id: uuid.UUID
    ) -> dict[int, int]:
        stmt = (
            sa.select(col(ProductReview.rating), sa.func.count())
            .where(
                col(ProductReview.product_id) == product_id,
                col(ProductReview.status) == ReviewStatus.APPROVED.value,
            )
            .group_by(col(ProductReview.rating))
        )
        rows = (await session.execute(stmt)).all()
        breakdown = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
        for star, count in rows:
            star_int = int(star)
            if 1 <= star_int <= 5:
                breakdown[star_int] = int(count)
        return breakdown

    async def list_admin(
        self,
        session: AsyncSession,
        *,
        status: ReviewStatus | None = None,
        product_id: uuid.UUID | None = None,
        rating: int | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[ProductReview], int]:
        conditions: list[sa.ColumnElement[bool]] = []
        if status is not None:
            conditions.append(col(ProductReview.status) == status.value)
        if product_id is not None:
            conditions.append(col(ProductReview.product_id) == product_id)
        if rating is not None:
            conditions.append(col(ProductReview.rating) == rating)

        count_stmt = sa.select(sa.func.count()).select_from(ProductReview)
        items_stmt = sa.select(ProductReview)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            items_stmt = items_stmt.where(*conditions)

        total = int((await session.execute(count_stmt)).scalar_one())
        items_stmt = (
            items_stmt.order_by(col(ProductReview.created_at).desc())
            .offset(offset)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total
