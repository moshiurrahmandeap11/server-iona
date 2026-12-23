"""Domain exceptions for the inventory module."""

from __future__ import annotations

from app.core.exceptions import ConflictError, NotFoundError, ValidationError


class VariantNotFoundError(NotFoundError):
    default_code = "VARIANT_NOT_FOUND"
    default_message = "পণ্যের ভ্যারিয়েন্টটি পাওয়া যায়নি।"


class InsufficientStockError(ConflictError):
    default_code = "INSUFFICIENT_STOCK"
    default_message = "পর্যাপ্ত স্টক নেই।"


class InvalidInventoryAdjustmentError(ValidationError):
    default_code = "INVALID_INVENTORY_ADJUSTMENT"
    default_message = "স্টক পরিবর্তনের তথ্যটি সঠিক নয়।"
