"""Pydantic schemas for the coupons module."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.coupons.enums import CouponAppliesTo, CouponDiscountType


class CouponLineItem(BaseModel):
    """Minimal cart/order item projection for category/product-scoped coupons."""

    product_id: uuid.UUID
    category_id: uuid.UUID | None = None
    line_total: int = Field(ge=0)  # integer poisha


@dataclass(frozen=True, slots=True)
class CouponCalculation:
    """Computed coupon discount breakdown (all monetary amounts in integer poisha)."""

    coupon_id: uuid.UUID
    code: str
    discount_type: str
    eligible_subtotal: int
    discount_amount: int  # applies to subtotal ONLY (0 for free_delivery)
    delivery_discount: int  # applies to delivery charge (0 unless free_delivery)
    free_delivery: bool

    @property
    def total_savings(self) -> int:
        return self.discount_amount + self.delivery_discount


class CouponValidateRequest(BaseModel):
    """Public request to validate a coupon against a cart subtotal and items."""

    code: str = Field(min_length=1, max_length=40)
    subtotal: int = Field(ge=0)
    delivery_charge: int = Field(default=0, ge=0)
    phone: str | None = Field(default=None, max_length=25)
    items: list[CouponLineItem] = Field(default_factory=list)

    @field_validator("code")
    @classmethod
    def _normalize_code(cls, value: str) -> str:
        return value.strip().upper()


class CouponValidateResponse(BaseModel):
    """Public response describing coupon eligibility and discount."""

    valid: bool
    code: str
    coupon_id: uuid.UUID | None = None
    discount_type: str | None = None
    discount_amount: int = 0
    delivery_discount: int = 0
    free_delivery: bool = False
    eligible_subtotal: int = 0
    message: str


class CouponCreateRequest(BaseModel):
    """Admin payload to create a new coupon."""

    code: str = Field(min_length=2, max_length=40)
    title: str = Field(min_length=1, max_length=150)
    title_bn: str = Field(min_length=1, max_length=150)
    description: str | None = None
    discount_type: CouponDiscountType
    discount_value: int = Field(ge=0)
    max_discount_amount: int | None = Field(default=None, ge=0)
    min_order_amount: int = Field(default=0, ge=0)
    usage_limit_total: int | None = Field(default=None, ge=1)
    usage_limit_per_user: int | None = Field(default=None, ge=1)
    applies_to: CouponAppliesTo = CouponAppliesTo.ALL
    category_ids: list[str] = Field(default_factory=list)
    product_ids: list[str] = Field(default_factory=list)
    starts_at: datetime
    expires_at: datetime
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def _normalize_code(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("কুপন কোড খালি রাখা যাবে না।")
        return cleaned


class CouponUpdateRequest(BaseModel):
    """Admin partial update payload for an existing coupon."""

    code: str | None = Field(default=None, min_length=2, max_length=40)
    title: str | None = Field(default=None, min_length=1, max_length=150)
    title_bn: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = None
    discount_type: CouponDiscountType | None = None
    discount_value: int | None = Field(default=None, ge=0)
    max_discount_amount: int | None = Field(default=None, ge=0)
    min_order_amount: int | None = Field(default=None, ge=0)
    usage_limit_total: int | None = Field(default=None, ge=1)
    usage_limit_per_user: int | None = Field(default=None, ge=1)
    applies_to: CouponAppliesTo | None = None
    category_ids: list[str] | None = None
    product_ids: list[str] | None = None
    starts_at: datetime | None = None
    expires_at: datetime | None = None
    is_active: bool | None = None

    @field_validator("code")
    @classmethod
    def _normalize_code(cls, value: str | None) -> str | None:
        return value.strip().upper() if value is not None else None


class CouponRead(BaseModel):
    """Serialized coupon model for admin views."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    title: str
    title_bn: str
    description: str | None = None
    discount_type: str
    discount_value: int
    max_discount_amount: int | None = None
    min_order_amount: int
    usage_limit_total: int | None = None
    usage_limit_per_user: int | None = None
    usage_count: int
    applies_to: str
    category_ids: list[str]
    product_ids: list[str]
    starts_at: datetime
    expires_at: datetime
    is_active: bool
    created_by: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class CouponUsageRead(BaseModel):
    """Serialized coupon usage entry."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    coupon_id: uuid.UUID
    order_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    customer_phone: str
    discount_applied: int
    used_at: datetime
