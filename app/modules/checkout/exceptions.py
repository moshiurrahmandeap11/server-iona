"""Domain exceptions for checkout and shipping zones."""

from __future__ import annotations

from app.core.exceptions import BadRequestError, NotFoundError


class ShippingZoneNotFoundError(NotFoundError):
    default_code = "SHIPPING_ZONE_NOT_FOUND"
    default_message = "ডেলিভারি জোনটি পাওয়া যায়নি।"


class EmptyCartError(BadRequestError):
    default_code = "CART_EMPTY"
    default_message = "আপনার কার্ট খালি। অর্ডার করার আগে পণ্য যোগ করুন।"


class MissingIdempotencyKeyError(BadRequestError):
    default_code = "MISSING_IDEMPOTENCY_KEY"
    default_message = "নিরাপদ অর্ডারের জন্য Idempotency-Key হেডার আবশ্যক।"


class BkashDetailsRequiredError(BadRequestError):
    default_code = "BKASH_DETAILS_REQUIRED"
    default_message = "অগ্রিম ডেলিভারি চার্জ/পেমেন্টের জন্য বিকাশ নম্বর ও TrxID প্রদান করুন।"
