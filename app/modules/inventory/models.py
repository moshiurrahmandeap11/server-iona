"""SQLModel table for stock_movements."""

from __future__ import annotations

import uuid

from sqlalchemy import Text
from sqlmodel import Field

from app.shared.base_model import BaseTable


class StockMovement(BaseTable, table=True):
    """Immutable-style ledger row tracking every stock quantity change."""

    __tablename__ = "stock_movements"  # type: ignore[assignment]

    variant_id: uuid.UUID = Field(
        foreign_key="product_variants.id",
        nullable=False,
        index=True,
    )
    change: int = Field(nullable=False)
    type: str = Field(max_length=32, nullable=False, index=True)
    reference_type: str | None = Field(default=None, max_length=64, nullable=True, index=True)
    reference_id: str | None = Field(default=None, max_length=120, nullable=True, index=True)
    note: str | None = Field(default=None, sa_type=Text(), nullable=True)  # type: ignore[arg-type]
    created_by: uuid.UUID | None = Field(
        default=None,
        foreign_key="users.id",
        nullable=True,
    )
    stock_after: int = Field(nullable=False)
