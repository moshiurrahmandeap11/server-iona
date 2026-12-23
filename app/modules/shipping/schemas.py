"""Pydantic schemas for manual courier shipments and tracking events."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.shipping.enums import ShipmentStatus


class ShipmentEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    shipment_id: UUID
    status: str
    message: str
    source: str
    occurred_at: datetime
    created_by: UUID | None = None
    created_at: datetime


class ShipmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_id: UUID
    courier_name: str
    tracking_code: str | None = None
    tracking_url: str | None = None
    cod_amount: int
    delivery_fee: int
    status: str
    shipped_at: datetime | None = None
    delivered_at: datetime | None = None
    note: str | None = None
    created_by: UUID | None = None
    events: list[ShipmentEventRead] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ShipOrderRequest(BaseModel):
    """Create a manual courier shipment and transition the order to `shipped`."""

    courier_name: str = Field(min_length=2, max_length=100)
    tracking_code: str | None = Field(default=None, max_length=120)
    tracking_url: str | None = Field(default=None, max_length=500)
    cod_amount: int | None = Field(default=None, ge=0)
    delivery_fee: int = Field(default=0, ge=0)
    note: str | None = Field(default=None, max_length=1000)


class ShipmentUpdateRequest(BaseModel):
    courier_name: str | None = Field(default=None, min_length=2, max_length=100)
    tracking_code: str | None = Field(default=None, max_length=120)
    tracking_url: str | None = Field(default=None, max_length=500)
    delivery_fee: int | None = Field(default=None, ge=0)
    status: ShipmentStatus | None = None
    note: str | None = Field(default=None, max_length=1000)


class ShipmentEventCreateRequest(BaseModel):
    status: ShipmentStatus
    message: str = Field(min_length=2, max_length=1000)
    occurred_at: datetime | None = None
