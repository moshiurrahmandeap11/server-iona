"""Coupons & discounts module (plan §15)."""

from app.modules.coupons.enums import CouponAppliesTo, CouponDiscountType
from app.modules.coupons.schemas import CouponCalculation, CouponLineItem
from app.modules.coupons.service import (
    calculate_coupon_discount,
    consume_coupon_locked,
    release_coupon_usage,
    validate_and_calculate,
)

__all__ = [
    "CouponAppliesTo",
    "CouponCalculation",
    "CouponDiscountType",
    "CouponLineItem",
    "calculate_coupon_discount",
    "consume_coupon_locked",
    "release_coupon_usage",
    "validate_and_calculate",
]
