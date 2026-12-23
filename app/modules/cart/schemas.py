"""Pydantic schemas for shopping cart."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class CartItemAddRequest(BaseModel):
    variant_id: UUID
    quantity: int = Field(default=1, ge=1, le=10)


class CartItemUpdateRequest(BaseModel):
    quantity: int = Field(ge=1, le=10)


class CartCouponRequest(BaseModel):
    code: str = Field(min_length=2, max_length=40)

    @field_validator("code", mode="before")
    @classmethod
    def _clean(cls, value: str) -> str:
        return str(value).strip().upper()


class CartItemRead(BaseModel):
    id: UUID
    variant_id: UUID
    product_id: UUID
    product_name: str
    product_name_bn: str | None = None
    slug: str
    variant_title: str | None = None
    sku: str
    image_url: str | None = None
    unit_price: int
    compare_at_price: int | None = None
    quantity: int
    line_total: int
    available_stock: int
    allow_backorder: bool


class CartResponse(BaseModel):
    id: UUID | None = None
    items: list[CartItemRead] = Field(default_factory=list)
    item_count: int = 0
    subtotal: int = 0
    coupon_code: str | None = None
    discount_total: int = 0
    free_delivery: bool = False
    coupon_error: str | None = None
