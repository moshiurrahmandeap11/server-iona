"""Domain exceptions for cart."""

from __future__ import annotations

from app.core.exceptions import BadRequestError, NotFoundError


class CartItemNotFoundError(NotFoundError):
    default_code = "CART_ITEM_NOT_FOUND"
    default_message = "কার্টে পণ্যটি পাওয়া যায়নি।"


class CartVariantUnavailableError(BadRequestError):
    default_code = "VARIANT_UNAVAILABLE"
    default_message = "এই পণ্যটি বর্তমানে অর্ডারের জন্য উপলব্ধ নয়।"


class CartInsufficientStockError(BadRequestError):
    default_code = "INSUFFICIENT_STOCK"
    default_message = "এই পণ্যটির পর্যাপ্ত স্টক নেই।"
