"""SQLModel table definition for product reviews."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field

from app.shared.base_model import BaseTable
from app.shared.enums import ReviewStatus


def _json_array_type() -> sa.JSON:
    return sa.JSON().with_variant(JSONB(), "postgresql")


class ProductReview(BaseTable, table=True):
    """Customer rating and review for a product (verified purchase checked against orders)."""

    __tablename__ = "product_reviews"  # type: ignore[assignment]
    __table_args__ = (
        sa.CheckConstraint("rating >= 1 AND rating <= 5", name="ck_product_reviews_rating_range"),
        sa.CheckConstraint("helpful_count >= 0", name="ck_product_reviews_helpful_nonneg"),
    )

    product_id: uuid.UUID = Field(
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    user_id: uuid.UUID = Field(
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    order_id: uuid.UUID | None = Field(
        default=None,
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("orders.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    order_item_id: uuid.UUID | None = Field(
        default=None,
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("order_items.id", ondelete="SET NULL"),
            nullable=True,
            unique=True,
        ),
    )
    rating: int = Field(
        sa_column=sa.Column(sa.SmallInteger(), nullable=False, index=True)
    )
    title: str | None = Field(default=None, max_length=150)
    comment: str = Field(sa_column=sa.Column(sa.Text(), nullable=False))
    images: list[str] = Field(
        default_factory=list,
        sa_column=sa.Column(_json_array_type(), nullable=False, default=list),
    )
    is_verified_purchase: bool = Field(default=False, index=True, nullable=False)
    status: str = Field(
        default=ReviewStatus.PENDING.value,
        sa_column=sa.Column(
            sa.String(20),
            nullable=False,
            default=ReviewStatus.PENDING.value,
            index=True,
        ),
    )
    admin_reply: str | None = Field(default=None, sa_column=sa.Column(sa.Text(), nullable=True))
    replied_by: uuid.UUID | None = Field(
        default=None,
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    replied_at: datetime | None = Field(
        default=None,
        sa_type=sa.DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )
    helpful_count: int = Field(default=0, nullable=False)
