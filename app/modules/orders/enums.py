"""Enumerations for the orders module."""

from __future__ import annotations

from enum import StrEnum


class OrderStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    PROCESSING = "processing"
    SHIPPED = "shipped"
    ON_HOLD = "on_hold"
    DELIVERED = "delivered"
    PARTIAL_DELIVERED = "partial_delivered"
    RETURNED = "returned"
    CANCELLED = "cancelled"


class OrderPaymentMethod(StrEnum):
    COD_WITH_ADVANCE = "cod_with_advance"
    BKASH_FULL = "bkash_full"
    COD_NO_ADVANCE = "cod_no_advance"


class OrderPaymentStatus(StrEnum):
    UNPAID = "unpaid"
    PENDING_VERIFICATION = "pending_verification"
    PARTIAL_PAID = "partial_paid"
    PAID = "paid"
    REFUNDED = "refunded"


class OrderSource(StrEnum):
    WEB = "web"
    CHATBOT = "chatbot"
    PHONE = "phone"
    FACEBOOK = "facebook"
    ADMIN = "admin"
