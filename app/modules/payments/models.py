"""SQLModel table for bKash manual advance and COD payment records."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field

from app.shared.base_model import BaseTable

_JSONB = sa.JSON().with_variant(JSONB(), "postgresql")


class Payment(BaseTable, table=True):
    """Order payment entry supporting bKash Personal advance and remaining COD."""

    __tablename__ = "payments"  # type: ignore[assignment]

    order_id: UUID = Field(
        sa_column=Column(
            ForeignKey("orders.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        ),
    )
    method: str = Field(sa_column=Column(String(32), index=True, nullable=False))
    purpose: str = Field(sa_column=Column(String(32), nullable=False))
    amount: int = Field(sa_column=Column(Integer, nullable=False))
    status: str = Field(sa_column=Column(String(32), index=True, nullable=False))
    bkash_sender_number: str | None = Field(
        default=None, sa_column=Column(String(20), nullable=True)
    )
    bkash_trx_id: str | None = Field(
        default=None, sa_column=Column(String(64), unique=True, index=True, nullable=True)
    )
    verified_by: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    verified_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )
    rejection_reason: str | None = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    collected_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )
    meta: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(_JSONB, nullable=False),
    )
