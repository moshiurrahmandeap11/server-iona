"""Pydantic schemas for orders, items, history, and admin manual order creation."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.modules.orders.enums import OrderPaymentMethod, OrderStatus
from app.shared.phone import normalize_bd_phone


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    product_id: UUID | None = None
    variant_id: UUID | None = None
    product_name: str
    product_name_bn: str | None = None
    variant_title: str | None = None
    sku: str
    image_url: str | None = None
    unit_price: int
    quantity: int
    line_total: int


class OrderStatusHistoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    from_status: str | None = None
    to_status: str
    changed_by: UUID | None = None
    note: str | None = None
    created_at: datetime


class OrderSummaryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_number: str
    customer_name: str
    customer_phone: str
    customer_email: str | None = None
    subtotal: int
    discount_total: int
    delivery_charge: int
    total: int
    advance_required: int
    advance_paid: int
    cod_due: int
    payment_method: str
    payment_status: str
    status: str
    source: str
    coupon_code: str | None = None
    contact_attempts: int = 0
    last_contacted_at: datetime | None = None
    created_at: datetime


class OrderDetailRead(OrderSummaryRead):
    user_id: UUID | None = None
    shipping_address: dict[str, Any] = Field(default_factory=dict)
    shipping_zone_id: UUID | None = None
    external_ref: str | None = None
    customer_note: str | None = None
    internal_note: str | None = None
    items: list[OrderItemRead] = Field(default_factory=list)
    status_history: list[OrderStatusHistoryRead] = Field(default_factory=list)
    updated_at: datetime


class CustomerCancelOrderRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class ManualOrderItemInput(BaseModel):
    variant_id: UUID
    quantity: int = Field(ge=1, le=100)


class ShippingAddressInput(BaseModel):
    recipient_name: str = Field(min_length=2, max_length=150)
    phone: str = Field(min_length=10, max_length=25)
    division: str = Field(min_length=2, max_length=80)
    district: str = Field(min_length=2, max_length=80)
    area: str = Field(min_length=2, max_length=120)
    address_line: str = Field(min_length=5, max_length=500)
    landmark: str | None = Field(default=None, max_length=255)

    @field_validator("phone", mode="before")
    @classmethod
    def _clean_phone(cls, value: str) -> str:
        return normalize_bd_phone(value)


class AdminManualOrderCreateRequest(BaseModel):
    """Admin manual order creation from phone, Facebook, or admin panel."""

    source: Literal["phone", "facebook", "admin"] = "phone"
    external_ref: str | None = Field(default=None, max_length=500)
    customer_name: str = Field(min_length=2, max_length=150)
    customer_phone: str = Field(min_length=10, max_length=25)
    customer_email: EmailStr | None = None
    shipping_address: ShippingAddressInput
    shipping_zone_id: UUID | None = None
    delivery_charge_override: int | None = Field(default=None, ge=0)
    coupon_code: str | None = Field(default=None, max_length=40)
    payment_method: OrderPaymentMethod = OrderPaymentMethod.COD_WITH_ADVANCE
    bkash_sender_number: str | None = Field(default=None, max_length=25)
    bkash_trx_id: str | None = Field(default=None, max_length=64)
    customer_note: str | None = Field(default=None, max_length=1000)
    internal_note: str | None = Field(default=None, max_length=1000)
    items: list[ManualOrderItemInput] = Field(min_length=1)

    @field_validator("customer_phone", mode="before")
    @classmethod
    def _clean_phone(cls, value: str) -> str:
        return normalize_bd_phone(value)

    @field_validator("bkash_sender_number", mode="before")
    @classmethod
    def _clean_sender(cls, value: str | None) -> str | None:
        if not value or not str(value).strip():
            return None
        return normalize_bd_phone(str(value))


class AdminOrderPatchRequest(BaseModel):
    internal_note: str | None = Field(default=None, max_length=2000)
    external_ref: str | None = Field(default=None, max_length=500)


class AdminOrderStatusRequest(BaseModel):
    status: OrderStatus
    note: str | None = Field(default=None, max_length=1000)


class AdminBulkStatusRequest(BaseModel):
    order_ids: list[UUID] = Field(min_length=1, max_length=100)
    status: OrderStatus
    note: str | None = Field(default=None, max_length=1000)


class AdminBulkStatusResponse(BaseModel):
    updated: list[UUID]
    failed: list[dict[str, str]]


class AdminContactLogRequest(BaseModel):
    note: str = Field(min_length=2, max_length=1000)
