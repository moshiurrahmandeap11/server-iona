"""Business logic for product reviews, moderation, and rating aggregation."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.modules.catalog.service import CatalogService
from app.modules.notifications.service import create_admin_notification
from app.modules.reviews.exceptions import (
    DuplicateReviewError,
    ReviewNotFoundError,
    ReviewPermissionError,
    ReviewProductNotFoundError,
)
from app.modules.reviews.models import ProductReview
from app.modules.reviews.repository import ReviewRepository
from app.modules.reviews.schemas import (
    HelpfulVoteResponse,
    ProductReviewCreate,
    ProductReviewRead,
    ProductReviewsResponse,
    ProductReviewUpdate,
)
from app.modules.settings.service import get_setting
from app.shared.base_model import utc_now
from app.shared.enums import ReviewStatus
from app.shared.pagination import Page

logger = get_logger(__name__)

SettingGetter = Callable[[AsyncSession, str, object], Awaitable[object]]


def compute_rating_stats(breakdown: dict[int, int]) -> tuple[float, int]:
    """Compute (rating_avg, rating_count) from a {1..5: count} histogram."""
    total_count = sum(int(breakdown.get(star, 0)) for star in range(1, 6))
    if total_count <= 0:
        return 0.0, 0
    weighted_sum = sum(star * int(breakdown.get(star, 0)) for star in range(1, 6))
    return round(weighted_sum / total_count, 2), total_count


class ReviewService:
    """Application service handling review creation, verified purchase checks, and moderation."""

    def __init__(
        self,
        *,
        repository: ReviewRepository | None = None,
        catalog_service: CatalogService | None = None,
        setting_getter: SettingGetter | None = None,
    ) -> None:
        self.repository = repository or ReviewRepository()
        self.catalog_service = catalog_service or CatalogService()
        self._setting_getter: SettingGetter = setting_getter or get_setting

    async def _require_approval(self, session: AsyncSession) -> bool:
        val = await self._setting_getter(session, "reviews.require_approval", True)
        return bool(val)

    async def _sync_product_rating(self, session: AsyncSession, product_id: uuid.UUID) -> None:
        breakdown = await self.repository.get_rating_breakdown(session, product_id)
        avg, count = compute_rating_stats(breakdown)
        await self.catalog_service.update_product_rating_stats(session, product_id, avg, count)

    async def list_product_reviews(
        self,
        session: AsyncSession,
        slug: str,
        *,
        rating: int | None = None,
        verified_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> ProductReviewsResponse:
        product_id = await self.repository.get_active_product_id_by_slug(session, slug)
        if product_id is None:
            raise ReviewProductNotFoundError()

        offset = (page - 1) * page_size
        rows, total = await self.repository.list_public_for_product(
            session,
            product_id=product_id,
            rating=rating,
            verified_only=verified_only,
            offset=offset,
            limit=page_size,
        )
        breakdown = await self.repository.get_rating_breakdown(session, product_id)
        avg, count = compute_rating_stats(breakdown)
        base_page = Page.create(
            items=[ProductReviewRead.model_validate(r) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
        )
        return ProductReviewsResponse(
            **base_page.model_dump(),
            rating_avg=avg,
            rating_count=count,
            breakdown=breakdown,
        )

    async def create_review(
        self,
        session: AsyncSession,
        *,
        slug: str,
        user_id: uuid.UUID,
        payload: ProductReviewCreate,
    ) -> ProductReviewRead:
        product_id = await self.repository.get_active_product_id_by_slug(session, slug)
        if product_id is None:
            raise ReviewProductNotFoundError()

        verified = await self.repository.find_verified_order_item(
            session, user_id=user_id, product_id=product_id
        )
        order_id: uuid.UUID | None = None
        order_item_id: uuid.UUID | None = None
        is_verified = False
        if verified is not None:
            order_id, order_item_id = verified
            is_verified = True
        elif await self.repository.has_existing_unlinked_review(
            session, user_id=user_id, product_id=product_id
        ):
            raise DuplicateReviewError()

        require_approval = await self._require_approval(session)
        initial_status = (
            ReviewStatus.PENDING.value if require_approval else ReviewStatus.APPROVED.value
        )

        review = ProductReview(
            product_id=product_id,
            user_id=user_id,
            order_id=order_id,
            order_item_id=order_item_id,
            rating=payload.rating,
            title=payload.title.strip() if payload.title else None,
            comment=payload.comment.strip(),
            images=list(payload.images),
            is_verified_purchase=is_verified,
            status=initial_status,
        )
        saved = await self.repository.create(session, review)

        if require_approval:
            try:
                await create_admin_notification(
                    session,
                    type="review_pending",
                    title="নতুন পণ্য রিভিউ অনুমোদনের অপেক্ষায়",
                    body=f"{payload.rating} স্টার রিভিউ জমা পড়েছে ({slug})।",
                    link=f"/reviews/{saved.id}",
                )
            except Exception as exc:
                logger.warning("review_pending_notification_failed", error=str(exc))
        else:
            await self._sync_product_rating(session, product_id)

        await session.commit()
        return ProductReviewRead.model_validate(saved)

    async def update_my_review(
        self,
        session: AsyncSession,
        *,
        review_id: uuid.UUID,
        user_id: uuid.UUID,
        payload: ProductReviewUpdate,
    ) -> ProductReviewRead:
        review = await self.repository.get_by_id(session, review_id)
        if review is None:
            raise ReviewNotFoundError()
        if review.user_id != user_id:
            raise ReviewPermissionError()

        was_approved = review.status == ReviewStatus.APPROVED.value
        data = payload.model_dump(exclude_unset=True)
        if "rating" in data and data["rating"] is not None:
            review.rating = data["rating"]
        if "title" in data:
            review.title = data["title"].strip() if data["title"] else None
        if "comment" in data and data["comment"] is not None:
            review.comment = data["comment"].strip()
        if "images" in data and data["images"] is not None:
            review.images = list(data["images"])

        if await self._require_approval(session):
            review.status = ReviewStatus.PENDING.value
        review.updated_at = utc_now()
        session.add(review)
        await session.flush()

        if was_approved or review.status == ReviewStatus.APPROVED.value:
            await self._sync_product_rating(session, review.product_id)

        await session.commit()
        await session.refresh(review)
        return ProductReviewRead.model_validate(review)

    async def delete_my_review(
        self, session: AsyncSession, *, review_id: uuid.UUID, user_id: uuid.UUID
    ) -> None:
        review = await self.repository.get_by_id(session, review_id)
        if review is None:
            raise ReviewNotFoundError()
        if review.user_id != user_id:
            raise ReviewPermissionError()

        was_approved = review.status == ReviewStatus.APPROVED.value
        product_id = review.product_id
        await self.repository.delete(session, review)
        if was_approved:
            await self._sync_product_rating(session, product_id)
        await session.commit()

    async def mark_helpful(
        self, session: AsyncSession, *, review_id: uuid.UUID
    ) -> HelpfulVoteResponse:
        review = await self.repository.get_by_id(session, review_id)
        if review is None or review.status != ReviewStatus.APPROVED.value:
            raise ReviewNotFoundError()
        review.helpful_count += 1
        review.updated_at = utc_now()
        session.add(review)
        await session.commit()
        return HelpfulVoteResponse(review_id=review.id, helpful_count=review.helpful_count)

    # ------------------------------------------------------------------
    # Admin moderation
    # ------------------------------------------------------------------

    async def list_admin_reviews(
        self,
        session: AsyncSession,
        *,
        status: ReviewStatus | None = None,
        product_id: uuid.UUID | None = None,
        rating: int | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Page[ProductReviewRead]:
        offset = (page - 1) * page_size
        rows, total = await self.repository.list_admin(
            session,
            status=status,
            product_id=product_id,
            rating=rating,
            offset=offset,
            limit=page_size,
        )
        return Page.create(
            items=[ProductReviewRead.model_validate(r) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def moderate_review(
        self,
        session: AsyncSession,
        *,
        review_id: uuid.UUID,
        new_status: ReviewStatus,
    ) -> ProductReviewRead:
        review = await self.repository.get_by_id(session, review_id)
        if review is None:
            raise ReviewNotFoundError()
        review.status = new_status.value
        review.updated_at = utc_now()
        session.add(review)
        await session.flush()
        await self._sync_product_rating(session, review.product_id)
        await session.commit()
        await session.refresh(review)
        return ProductReviewRead.model_validate(review)

    async def reply_to_review(
        self,
        session: AsyncSession,
        *,
        review_id: uuid.UUID,
        admin_id: uuid.UUID,
        reply: str,
    ) -> ProductReviewRead:
        review = await self.repository.get_by_id(session, review_id)
        if review is None:
            raise ReviewNotFoundError()
        now = utc_now()
        review.admin_reply = reply.strip()
        review.replied_by = admin_id
        review.replied_at = now
        review.updated_at = now
        session.add(review)
        await session.commit()
        await session.refresh(review)
        return ProductReviewRead.model_validate(review)

    async def admin_delete_review(
        self, session: AsyncSession, *, review_id: uuid.UUID
    ) -> None:
        review = await self.repository.get_by_id(session, review_id)
        if review is None:
            raise ReviewNotFoundError()
        was_approved = review.status == ReviewStatus.APPROVED.value
        product_id = review.product_id
        await self.repository.delete(session, review)
        if was_approved:
            await self._sync_product_rating(session, product_id)
        await session.commit()
