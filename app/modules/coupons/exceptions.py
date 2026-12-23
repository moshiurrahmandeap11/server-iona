"""Domain exceptions for the coupons module."""

from __future__ import annotations

from app.core.exceptions import ConflictError, NotFoundError, ValidationError


class CouponNotFoundError(NotFoundError):
    default_code = "COUPON_NOT_FOUND"
    default_message = "কুপনটি পাওয়া যায়নি।"


class CouponCodeExistsError(ConflictError):
    default_code = "COUPON_CODE_EXISTS"
    default_message = "এই কুপন কোডটি ইতিমধ্যে ব্যবহৃত হয়েছে।"


class CouponInvalidError(ValidationError):
    default_code = "COUPON_INVALID"
    default_message = "কুপন কোডটি এই অর্ডারের জন্য প্রযোজ্য নয়।"


class CouponValidationError(ValidationError):
    default_code = "COUPON_VALIDATION_ERROR"
    default_message = "কুপনের তথ্য সঠিক নয়।"
