"""Pydantic schemas for shipping zones, checkout quote, and checkout submission."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.modules.orders.schemas import OrderDetailRead, ShippingAddressInput
from app.modules.payments.schemas import normalize_bkash_trx_id
from app.shared.phone import normalize_bd_phone


class ShippingZoneRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    name_bn: str
    districts: list[str] = Field(default_factory=list)
    charge: int
    estimated_days: str
    estimated_days_bn: str
    sort_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ShippingZoneCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    name_bn: str = Field(min_length=2, max_length=120)
    districts: list[str] = Field(default_factory=list)
    charge: int = Field(ge=0)
    estimated_days: str = Field(min_length=1, max_length=60)
    estimated_days_bn: str = Field(min_length=1, max_length=60)
    sort_order: int = Field(default=0, ge=0)
    is_active: bool = True


class ShippingZoneUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    name_bn: str | None = Field(default=None, min_length=2, max_length=120)
    districts: list[str] | None = None
    charge: int | None = Field(default=None, ge=0)
    estimated_days: str | None = Field(default=None, min_length=1, max_length=60)
    estimated_days_bn: str | None = Field(default=None, min_length=1, max_length=60)
    sort_order: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class PaymentMethodsResponse(BaseModel):
    bkash_enabled: bool
    bkash_number: str
    bkash_account_type: str
    bkash_instructions_bn: str
    bkash_instructions_en: str
    cod_enabled: bool
    cod_require_delivery_advance: bool


class CheckoutQuoteRequest(BaseModel):
    shipping_zone_id: UUID | None = None
    district: str | None = Field(default=None, max_length=80)
    coupon_code: str | None = Field(default=None, max_length=40)
    payment_method: Literal["cod_with_advance", "bkash_full"] = "cod_with_advance"
    customer_phone: str | None = Field(default=None, max_length=25)

    @field_validator("customer_phone", mode="before")
    @classmethod
    def _clean_phone(cls, value: str | None) -> str | None:
        if not value or not str(value).strip():
            return None
        return normalize_bd_phone(str(value))


class CheckoutQuoteResponse(BaseModel):
    shipping_zone_id: UUID | None = None
    shipping_zone_name: str
    shipping_zone_name_bn: str
    estimated_days_bn: str
    subtotal: int
    discount_total: int
    delivery_charge: int
    free_delivery: bool
    total: int
    payment_method: str
    advance_required: int
    cod_due: int
    bkash_required: bool
    coupon_code: str | None = None
    coupon_error: str | None = None


class CheckoutSubmitRequest(BaseModel):
    customer_name: str = Field(min_length=2, max_length=150)
    customer_phone: str = Field(min_length=10, max_length=25)
    customer_email: EmailStr | None = None
    shipping_address: ShippingAddressInput
    shipping_zone_id: UUID | None = None
    coupon_code: str | None = Field(default=None, max_length=40)
    payment_method: Literal["cod_with_advance", "bkash_full"] = "cod_with_advance"
    bkash_sender_number: str | None = Field(default=None, max_length=25)
    bkash_trx_id: str | None = Field(default=None, max_length=32)
    customer_note: str | None = Field(default=None, max_length=1000)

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

    @field_validator("bkash_trx_id", mode="before")
    @classmethod
    def _clean_trx(cls, value: str | None) -> str | None:
        if not value or not str(value).strip():
            return None
        return normalize_bkash_trx_id(str(value))


class CheckoutSubmitResponse(BaseModel):
    order: OrderDetailRead
    idempotent_replay: bool = False
