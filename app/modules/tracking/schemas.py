"""Pydantic schemas for public and customer order tracking."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.shared.phone import normalize_bd_phone


class PublicTrackRequest(BaseModel):
    order_number: str = Field(min_length=5, max_length=32)
    phone: str = Field(min_length=10, max_length=25)

    @field_validator("order_number", mode="before")
    @classmethod
    def _clean_order_number(cls, value: str) -> str:
        return str(value).strip().upper()

    @field_validator("phone", mode="before")
    @classmethod
    def _clean_phone(cls, value: str) -> str:
        return normalize_bd_phone(value)


class TrackingTimelineItem(BaseModel):
    source: str  # "order" | "shipment"
    status: str
    message_bn: str
    note: str | None = None
    occurred_at: datetime


class TrackingShipmentSummary(BaseModel):
    courier_name: str
    tracking_code: str | None = None
    tracking_url: str | None = None
    status: str
    shipped_at: datetime | None = None
    delivered_at: datetime | None = None


class PublicTrackingResponse(BaseModel):
    """Privacy-safe public tracking response (masked phone, no full street address)."""

    order_number: str
    status: str
    payment_method: str
    payment_status: str
    customer_phone_masked: str
    district: str | None = None
    total: int
    advance_paid: int
    cod_due: int
    shipment: TrackingShipmentSummary | None = None
    timeline: list[TrackingTimelineItem] = Field(default_factory=list)
    created_at: datetime


class CustomerTrackingResponse(PublicTrackingResponse):
    """Full tracking response for the authenticated owner."""

    customer_name: str
    customer_phone: str
    shipping_address: dict[str, Any] = Field(default_factory=dict)
