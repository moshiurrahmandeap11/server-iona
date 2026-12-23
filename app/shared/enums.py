"""Common StrEnum definitions shared across backend modules."""

from __future__ import annotations

from enum import StrEnum


class UserStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DELETED = "deleted"


class ProductStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


class OrderSource(StrEnum):
    WEB = "web"
    CHATBOT = "chatbot"
    PHONE = "phone"
    FACEBOOK = "facebook"
    ADMIN = "admin"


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


class PaymentMethod(StrEnum):
    COD_WITH_ADVANCE = "cod_with_advance"
    BKASH_FULL = "bkash_full"
    COD_NO_ADVANCE = "cod_no_advance"


class PaymentProvider(StrEnum):
    BKASH_MANUAL = "bkash_manual"
    COD = "cod"


class PaymentPurpose(StrEnum):
    DELIVERY_ADVANCE = "delivery_advance"
    FULL_ORDER = "full_order"
    REMAINING_COD = "remaining_cod"


class PaymentStatus(StrEnum):
    UNPAID = "unpaid"
    PENDING = "pending"
    PENDING_VERIFICATION = "pending_verification"
    PARTIAL_PAID = "partial_paid"
    VERIFIED = "verified"
    REJECTED = "rejected"
    COLLECTED = "collected"
    PAID = "paid"
    REFUNDED = "refunded"


class DiscountType(StrEnum):
    PERCENTAGE = "percentage"
    FIXED = "fixed"
    FREE_DELIVERY = "free_delivery"


class ShipmentStatus(StrEnum):
    READY = "ready"
    IN_TRANSIT = "in_transit"
    ON_HOLD = "on_hold"
    DELIVERED = "delivered"
    PARTIAL_DELIVERED = "partial_delivered"
    RETURNED = "returned"


class ReviewStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class SupportThreadStatus(StrEnum):
    OPEN = "open"
    PENDING_ADMIN = "pending_admin"
    WAITING_CUSTOMER = "waiting_customer"
    RESOLVED = "resolved"
    CLOSED = "closed"
