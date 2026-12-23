"""Public and customer API routes for product reviews."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, get_current_user
from app.modules.reviews.schemas import (
    HelpfulVoteResponse,
    ProductReviewCreate,
    ProductReviewRead,
    ProductReviewsResponse,
    ProductReviewUpdate,
)
from app.modules.reviews.service import ReviewService
from app.shared.schemas import MessageResponse

router = APIRouter(tags=["reviews"])


def get_review_service() -> ReviewService:
    """Dependency provider for ReviewService."""
    return ReviewService()


@router.get(
    "/products/{slug}/reviews",
    response_model=ProductReviewsResponse,
    operation_id="list_product_reviews",
    summary="List approved reviews for a product",
)
async def list_product_reviews(
    slug: str,
    rating: int | None = Query(default=None, ge=1, le=5),
    verified: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    service: ReviewService = Depends(get_review_service),
) -> ProductReviewsResponse:
    return await service.list_product_reviews(
        session,
        slug,
        rating=rating,
        verified_only=verified,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/products/{slug}/reviews",
    response_model=ProductReviewRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="create_product_review",
    summary="Submit a product review (login required)",
)
async def create_product_review(
    slug: str,
    payload: ProductReviewCreate,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser = Depends(get_current_user),
    service: ReviewService = Depends(get_review_service),
) -> ProductReviewRead:
    return await service.create_review(
        session,
        slug=slug,
        user_id=current_user.id,
        payload=payload,
    )


@router.patch(
    "/me/reviews/{review_id}",
    response_model=ProductReviewRead,
    operation_id="update_my_review",
    summary="Update your own review",
)
async def update_my_review(
    review_id: uuid.UUID,
    payload: ProductReviewUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser = Depends(get_current_user),
    service: ReviewService = Depends(get_review_service),
) -> ProductReviewRead:
    return await service.update_my_review(
        session,
        review_id=review_id,
        user_id=current_user.id,
        payload=payload,
    )


@router.delete(
    "/me/reviews/{review_id}",
    response_model=MessageResponse,
    operation_id="delete_my_review",
    summary="Delete your own review",
)
async def delete_my_review(
    review_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser = Depends(get_current_user),
    service: ReviewService = Depends(get_review_service),
) -> MessageResponse:
    await service.delete_my_review(session, review_id=review_id, user_id=current_user.id)
    return MessageResponse(message="আপনার রিভিউটি মুছে ফেলা হয়েছে।")


@router.post(
    "/reviews/{review_id}/helpful",
    response_model=HelpfulVoteResponse,
    operation_id="mark_review_helpful",
    summary="Mark an approved review as helpful",
)
async def mark_review_helpful(
    review_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    service: ReviewService = Depends(get_review_service),
) -> HelpfulVoteResponse:
    return await service.mark_helpful(session, review_id=review_id)
