"""Pydantic v2 schemas for the reviews module."""

from __future__ import annotations

import uuid
from datetime import datetime
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.shared.pagination import Page

MAX_REVIEW_IMAGES = 3
_ALLOWED_URL_SCHEMES = frozenset({"http", "https"})


def validate_review_images(urls: list[str] | None) -> list[str]:
    """Validate up to 3 safe http/https review image URLs."""
    if not urls:
        return []
    cleaned: list[str] = []
    for raw in urls:
        url = str(raw).strip()
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.scheme.lower() not in _ALLOWED_URL_SCHEMES or not parsed.netloc:
            raise ValueError("শুধুমাত্র বৈধ http/https ছবির লিংক গ্রহণযোগ্য।")
        if url not in cleaned:
            cleaned.append(url[:1024])
    if len(cleaned) > MAX_REVIEW_IMAGES:
        raise ValueError(f"সর্বোচ্চ {MAX_REVIEW_IMAGES}টি ছবি যুক্ত করা যাবে।")
    return cleaned


class ProductReviewCreate(BaseModel):
    rating: int = Field(ge=1, le=5)
    title: str | None = Field(default=None, max_length=150)
    comment: str = Field(min_length=2, max_length=2000)
    images: list[str] = Field(default_factory=list, max_length=MAX_REVIEW_IMAGES)

    @field_validator("images")
    @classmethod
    def _check_images(cls, value: list[str]) -> list[str]:
        return validate_review_images(value)


class ProductReviewUpdate(BaseModel):
    rating: int | None = Field(default=None, ge=1, le=5)
    title: str | None = Field(default=None, max_length=150)
    comment: str | None = Field(default=None, min_length=2, max_length=2000)
    images: list[str] | None = Field(default=None, max_length=MAX_REVIEW_IMAGES)

    @field_validator("images")
    @classmethod
    def _check_images(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return validate_review_images(value)


class ReviewAdminReply(BaseModel):
    reply: str = Field(min_length=1, max_length=2000)


class ProductReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    user_id: uuid.UUID
    order_id: uuid.UUID | None = None
    order_item_id: uuid.UUID | None = None
    rating: int
    title: str | None = None
    comment: str
    images: list[str] = Field(default_factory=list)
    is_verified_purchase: bool
    status: str
    admin_reply: str | None = None
    replied_by: uuid.UUID | None = None
    replied_at: datetime | None = None
    helpful_count: int
    created_at: datetime
    updated_at: datetime


class ProductReviewsResponse(Page[ProductReviewRead]):
    """Paginated approved reviews paired with product rating summary & histogram."""

    rating_avg: float = 0.0
    rating_count: int = 0
    breakdown: dict[int, int] = Field(
        default_factory=lambda: {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
    )


class HelpfulVoteResponse(BaseModel):
    review_id: uuid.UUID
    helpful_count: int
