"""SQLModel tables for guest & authenticated shopping carts (never stores prices)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlmodel import Field

from app.shared.base_model import BaseTable


class Cart(BaseTable, table=True):
    """Shopping cart owned by either an authenticated user or a guest cookie token hash."""

    __tablename__ = "carts"  # type: ignore[assignment]

    user_id: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("users.id", ondelete="CASCADE"),
            unique=True,
            index=True,
            nullable=True,
        ),
    )
    token_hash: str | None = Field(
        default=None,
        sa_column=Column(String(128), unique=True, index=True, nullable=True),
    )
    coupon_code: str | None = Field(
        default=None, sa_column=Column(String(40), nullable=True)
    )
    expires_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"index": True, "nullable": True},
    )


class CartItem(BaseTable, table=True):
    """Line item in a cart (prices are ALWAYS fetched live from catalog)."""

    __tablename__ = "cart_items"  # type: ignore[assignment]
    __table_args__ = (
        UniqueConstraint("cart_id", "variant_id", name="uq_cart_items_cart_variant"),
    )

    cart_id: UUID = Field(
        sa_column=Column(
            ForeignKey("carts.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        ),
    )
    variant_id: UUID = Field(
        sa_column=Column(
            ForeignKey("product_variants.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        ),
    )
    quantity: int = Field(sa_column=Column(Integer, nullable=False, default=1))
