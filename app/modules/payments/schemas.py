"""Pydantic schemas for payments."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.shared.phone import normalize_bd_phone

_TRX_RE = re.compile(r"^[A-Z0-9]{6,32}$")


def normalize_bkash_trx_id(raw: str) -> str:
    cleaned = str(raw).strip().upper()
    if not _TRX_RE.match(cleaned):
        raise ValueError("বিকাশ TrxID অবশ্যই ৬-৩২ অক্ষরের ইংরেজি অক্ষর ও সংখ্যা হতে হবে।")
    return cleaned


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_id: UUID
    method: str
    purpose: str
    amount: int
    status: str
    bkash_sender_number: str | None = None
    bkash_trx_id: str | None = None
    verified_by: UUID | None = None
    verified_at: datetime | None = None
    rejection_reason: str | None = None
    collected_at: datetime | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class PendingVerificationItem(PaymentRead):
    """Enriched pending bKash verification row so admin can call the customer."""

    order_number: str
    order_status: str
    customer_name: str
    customer_phone: str
    contact_attempts: int = 0
    last_contacted_at: datetime | None = None


class BkashRetryRequest(BaseModel):
    """Customer retries bKash TrxID after rejection (verified by order_number + phone)."""

    phone: str = Field(min_length=10, max_length=25)
    bkash_sender_number: str = Field(min_length=10, max_length=25)
    bkash_trx_id: str = Field(min_length=6, max_length=32)

    @field_validator("phone", "bkash_sender_number", mode="before")
    @classmethod
    def _clean_phone(cls, value: str) -> str:
        return normalize_bd_phone(value)

    @field_validator("bkash_trx_id", mode="before")
    @classmethod
    def _clean_trx(cls, value: str) -> str:
        return normalize_bkash_trx_id(value)


class PaymentRejectRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class PaymentRefundRequest(BaseModel):
    note: str | None = Field(default=None, max_length=500)
