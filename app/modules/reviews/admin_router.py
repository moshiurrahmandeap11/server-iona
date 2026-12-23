"""Admin API routes for moderating product reviews."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.reviews.schemas import ProductReviewRead, ReviewAdminReply
from app.modules.reviews.service import ReviewService
from app.shared.enums import ReviewStatus
from app.shared.pagination import Page
from app.shared.schemas import MessageResponse

admin_router = APIRouter(prefix="/admin/reviews", tags=["admin:reviews"])


def get_review_service() -> ReviewService:
    """Dependency provider for ReviewService."""
    return ReviewService()


@admin_router.get(
    "",
    response_model=Page[ProductReviewRead],
    operation_id="admin_list_reviews",
    summary="List reviews for moderation",
)
async def admin_list_reviews(
    review_status: ReviewStatus | None = Query(default=None, alias="status"),
    product_id: uuid.UUID | None = Query(default=None),
    rating: int | None = Query(default=None, ge=1, le=5),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("review:read")),
    service: ReviewService = Depends(get_review_service),
) -> Page[ProductReviewRead]:
    return await service.list_admin_reviews(
        session,
        status=review_status,
        product_id=product_id,
        rating=rating,
        page=page,
        page_size=page_size,
    )


@admin_router.post(
    "/{review_id}/approve",
    response_model=ProductReviewRead,
    operation_id="admin_approve_review",
    summary="Approve a review and update product ratings",
)
async def admin_approve_review(
    review_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("review:moderate")),
    service: ReviewService = Depends(get_review_service),
) -> ProductReviewRead:
    return await service.moderate_review(
        session, review_id=review_id, new_status=ReviewStatus.APPROVED
    )


@admin_router.post(
    "/{review_id}/reject",
    response_model=ProductReviewRead,
    operation_id="admin_reject_review",
    summary="Reject a review and update product ratings",
)
async def admin_reject_review(
    review_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("review:moderate")),
    service: ReviewService = Depends(get_review_service),
) -> ProductReviewRead:
    return await service.moderate_review(
        session, review_id=review_id, new_status=ReviewStatus.REJECTED
    )


@admin_router.post(
    "/{review_id}/reply",
    response_model=ProductReviewRead,
    operation_id="admin_reply_review",
    summary="Reply to a customer review",
)
async def admin_reply_review(
    review_id: uuid.UUID,
    payload: ReviewAdminReply,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser = Depends(require_permission("review:moderate")),
    service: ReviewService = Depends(get_review_service),
) -> ProductReviewRead:
    return await service.reply_to_review(
        session,
        review_id=review_id,
        admin_id=current_user.id,
        reply=payload.reply,
    )


@admin_router.delete(
    "/{review_id}",
    response_model=MessageResponse,
    operation_id="admin_delete_review",
    summary="Delete a product review",
)
async def admin_delete_review(
    review_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("review:delete")),
    service: ReviewService = Depends(get_review_service),
) -> MessageResponse:
    await service.admin_delete_review(session, review_id=review_id)
    return MessageResponse(message="রিভিউটি সফলভাবে মুছে ফেলা হয়েছে।")
