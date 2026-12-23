"""SQLModel table for wishlist_items."""

from __future__ import annotations

import uuid

from sqlalchemy import UniqueConstraint
from sqlmodel import Field

from app.shared.base_model import BaseTable


class WishlistItem(BaseTable, table=True):
    """Saved wishlist product belonging to a registered customer."""

    __tablename__ = "wishlist_items"  # type: ignore[assignment]
    __table_args__ = (
        UniqueConstraint("user_id", "product_id", name="uq_wishlist_user_product"),
    )

    user_id: uuid.UUID = Field(
        foreign_key="users.id",
        nullable=False,
        index=True,
    )
    product_id: uuid.UUID = Field(
        foreign_key="products.id",
        nullable=False,
        index=True,
    )
