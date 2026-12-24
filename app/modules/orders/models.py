"""SQLModel database tables for orders, order items (snapshots), and status history."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field

from app.modules.orders.enums import (
    OrderPaymentMethod,
    OrderPaymentStatus,
    OrderSource,
    OrderStatus,
)
from app.shared.base_model import BaseTable

_JSONB = sa.JSON().with_variant(JSONB(), "postgresql")


class Order(BaseTable, table=True):
    """Customer or manual (phone/Facebook/admin) order."""

    __tablename__ = "orders"  # type: ignore[assignment]

    order_number: str = Field(
        sa_column=Column(String(32), unique=True, index=True, nullable=False),
    )
    user_id: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("users.id", ondelete="SET NULL"),
            index=True,
            nullable=True,
        ),
    )
    customer_name: str = Field(sa_column=Column(String(150), nullable=False))
    customer_phone: str = Field(sa_column=Column(String(20), index=True, nullable=False))
    customer_email: str | None = Field(
        default=None, sa_column=Column(String(255), index=True, nullable=True)
    )
    shipping_address: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(_JSONB, nullable=False),
    )
    shipping_zone_id: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("shipping_zones.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    coupon_id: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("coupons.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    coupon_code: str | None = Field(
        default=None, sa_column=Column(String(40), nullable=True)
    )
    # Monetary values: integer poisha (৳1 = 100)
    subtotal: int = Field(sa_column=Column(Integer, nullable=False, default=0))
    discount_total: int = Field(sa_column=Column(Integer, nullable=False, default=0))
    delivery_charge: int = Field(sa_column=Column(Integer, nullable=False, default=0))
    total: int = Field(sa_column=Column(Integer, nullable=False, default=0))
    advance_required: int = Field(sa_column=Column(Integer, nullable=False, default=0))
    advance_paid: int = Field(sa_column=Column(Integer, nullable=False, default=0))
    cod_due: int = Field(sa_column=Column(Integer, nullable=False, default=0))

    payment_method: str = Field(
        default=OrderPaymentMethod.COD_WITH_ADVANCE.value,
        sa_column=Column(String(32), nullable=False),
    )
    payment_status: str = Field(
        default=OrderPaymentStatus.UNPAID.value,
        sa_column=Column(String(32), index=True, nullable=False),
    )
    status: str = Field(
        default=OrderStatus.PENDING.value,
        sa_column=Column(String(32), index=True, nullable=False),
    )
    source: str = Field(
        default=OrderSource.WEB.value,
        sa_column=Column(String(24), index=True, nullable=False),
    )
    external_ref: str | None = Field(
        default=None, sa_column=Column(String(500), nullable=True)
    )
    idempotency_key: str | None = Field(
        default=None, sa_column=Column(String(128), unique=True, nullable=True)
    )
    customer_note: str | None = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    internal_note: str | None = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    contact_attempts: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, default=0)
    )
    last_contacted_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )


class OrderItem(BaseTable, table=True):
    """Immutable snapshot of a purchased product variant."""

    __tablename__ = "order_items"  # type: ignore[assignment]

    order_id: UUID = Field(
        sa_column=Column(
            ForeignKey("orders.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        ),
    )
    product_id: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("products.id", ondelete="SET NULL"),
            index=True,
            nullable=True,
        ),
    )
    variant_id: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("product_variants.id", ondelete="SET NULL"),
            index=True,
            nullable=True,
        ),
    )
    product_name: str = Field(sa_column=Column(String(255), nullable=False))
    product_name_bn: str | None = Field(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    variant_title: str | None = Field(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    sku: str = Field(sa_column=Column(String(100), nullable=False))
    image_url: str | None = Field(
        default=None, sa_column=Column(String(500), nullable=True)
    )
    unit_price: int = Field(sa_column=Column(Integer, nullable=False))
    unit_cost: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))
    quantity: int = Field(sa_column=Column(Integer, nullable=False))
    line_total: int = Field(sa_column=Column(Integer, nullable=False))


class OrderStatusHistory(BaseTable, table=True):
    """Audit trail of every order status change."""

    __tablename__ = "order_status_history"  # type: ignore[assignment]

    order_id: UUID = Field(
        sa_column=Column(
            ForeignKey("orders.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        ),
    )
    from_status: str | None = Field(
        default=None, sa_column=Column(String(32), nullable=True)
    )
    to_status: str = Field(sa_column=Column(String(32), nullable=False))
    changed_by: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    note: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
