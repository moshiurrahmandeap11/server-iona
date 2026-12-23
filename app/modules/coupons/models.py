"""SQLModel tables for coupons and coupon_usages."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import CheckConstraint, Column, DateTime, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field

from app.modules.coupons.enums import CouponAppliesTo
from app.shared.base_model import BaseTable, utc_now

JSON_TYPE = sa.JSON().with_variant(JSONB(), "postgresql")


class Coupon(BaseTable, table=True):
    """Discount coupon rule (percentage, fixed poisha, or free delivery)."""

    __tablename__ = "coupons"  # type: ignore[assignment]
    __table_args__ = (
        CheckConstraint("discount_value >= 0", name="ck_coupons_discount_value_nonneg"),
        CheckConstraint("min_order_amount >= 0", name="ck_coupons_min_order_nonneg"),
        CheckConstraint("usage_count >= 0", name="ck_coupons_usage_count_nonneg"),
    )

    code: str = Field(
        sa_column=sa.Column(sa.String(40), unique=True, index=True, nullable=False)
    )
    title: str = Field(max_length=150, nullable=False)
    title_bn: str = Field(max_length=150, nullable=False)
    description: str | None = Field(default=None, sa_type=Text(), nullable=True)  # type: ignore[arg-type]
    discount_type: str = Field(max_length=24, nullable=False, index=True)
    discount_value: int = Field(nullable=False)  # 1-100 (%) | poisha (fixed) | 0 (free_delivery)
    max_discount_amount: int | None = Field(default=None, nullable=True)  # poisha
    min_order_amount: int = Field(default=0, nullable=False)  # poisha
    usage_limit_total: int | None = Field(default=None, nullable=True)
    usage_limit_per_user: int | None = Field(default=None, nullable=True)
    usage_count: int = Field(default=0, nullable=False)
    applies_to: str = Field(default=CouponAppliesTo.ALL.value, max_length=24, nullable=False)
    category_ids: list[str] = Field(
        default_factory=list,
        sa_column=Column(JSON_TYPE, nullable=False, default=list),
    )
    product_ids: list[str] = Field(
        default_factory=list,
        sa_column=Column(JSON_TYPE, nullable=False, default=list),
    )
    starts_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": False},
    )
    expires_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": False},
    )
    is_active: bool = Field(default=True, index=True, nullable=False)
    created_by: uuid.UUID | None = Field(
        default=None,
        foreign_key="users.id",
        nullable=True,
    )


class CouponUsage(BaseTable, table=True):
    """Per-order coupon redemption log."""

    __tablename__ = "coupon_usages"  # type: ignore[assignment]
    __table_args__ = (
        CheckConstraint("discount_applied >= 0", name="ck_coupon_usages_discount_nonneg"),
    )

    coupon_id: uuid.UUID = Field(
        foreign_key="coupons.id",
        nullable=False,
        index=True,
    )
    order_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="orders.id",
        nullable=True,
        index=True,
    )
    user_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="users.id",
        nullable=True,
        index=True,
    )
    customer_phone: str = Field(max_length=11, nullable=False, index=True)
    discount_applied: int = Field(nullable=False)  # integer poisha
    used_at: datetime = Field(
        default_factory=utc_now,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": False},
    )
