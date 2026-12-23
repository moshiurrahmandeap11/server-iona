"""Enumerations for payments."""

from __future__ import annotations

from enum import StrEnum


class PaymentMethod(StrEnum):
    BKASH_MANUAL = "bkash_manual"
    COD = "cod"


class PaymentPurpose(StrEnum):
    DELIVERY_ADVANCE = "delivery_advance"
    FULL_ORDER = "full_order"
    REMAINING_COD = "remaining_cod"


class PaymentStatus(StrEnum):
    PENDING = "pending"
    PENDING_VERIFICATION = "pending_verification"
    VERIFIED = "verified"
    REJECTED = "rejected"
    COLLECTED = "collected"
    REFUNDED = "refunded"
