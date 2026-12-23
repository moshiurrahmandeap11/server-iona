"""Enums for the coupons module."""

from __future__ import annotations

from enum import StrEnum


class CouponDiscountType(StrEnum):
    """Supported coupon discount strategies."""

    PERCENTAGE = "percentage"
    FIXED = "fixed"
    FREE_DELIVERY = "free_delivery"


class CouponAppliesTo(StrEnum):
    """Scope to which a coupon applies."""

    ALL = "all"
    CATEGORIES = "categories"
    PRODUCTS = "products"
