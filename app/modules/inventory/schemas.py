"""Pydantic schemas for the inventory module."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.inventory.enums import MANUAL_ADJUSTMENT_TYPES, StockMovementType


class InventoryItemRead(BaseModel):
    """Current inventory snapshot for a product variant."""

    variant_id: uuid.UUID
    product_id: uuid.UUID
    product_name: str
    product_name_bn: str
    sku: str
    title: str
    stock_quantity: int
    reserved_quantity: int
    available_quantity: int
    low_stock_threshold: int
    allow_backorder: bool
    is_active: bool
    is_low_stock: bool


class StockMovementRead(BaseModel):
    """Serialized stock movement ledger entry."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    variant_id: uuid.UUID
    change: int
    type: str
    reference_type: str | None = None
    reference_id: str | None = None
    note: str | None = None
    created_by: uuid.UUID | None = None
    stock_after: int
    created_at: datetime


class InventoryAdjustRequest(BaseModel):
    """Admin manual stock adjustment request."""

    variant_id: uuid.UUID
    change: int
    type: StockMovementType = StockMovementType.ADJUSTMENT
    reference_type: str | None = Field(default="manual_adjustment", max_length=64)
    reference_id: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("change")
    @classmethod
    def _must_be_nonzero(cls, value: int) -> int:
        if value == 0:
            raise ValueError("স্টক পরিবর্তনের পরিমাণ শূন্য হতে পারবে না।")
        return value

    @field_validator("type")
    @classmethod
    def _must_be_manual_type(cls, value: StockMovementType) -> StockMovementType:
        if value not in MANUAL_ADJUSTMENT_TYPES:
            raise ValueError(
                "ম্যানুয়াল অ্যাডজাস্টমেন্টে শুধুমাত্র restock, return, adjustment বা damage ব্যবহার করুন।"
            )
        return value


class InventoryAdjustResponse(BaseModel):
    """Result returned after an admin stock adjustment."""

    variant_id: uuid.UUID
    sku: str
    stock_quantity: int
    reserved_quantity: int
    available_quantity: int
    low_stock_threshold: int
    low_stock_triggered: bool
    movement: StockMovementRead
