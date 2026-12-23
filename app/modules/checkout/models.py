"""SQLModel table for Netrokona-centric delivery zones."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import Boolean, Column, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field

from app.shared.base_model import BaseTable

_JSONB = sa.JSON().with_variant(JSONB(), "postgresql")


class ShippingZone(BaseTable, table=True):
    """Variable delivery charge zone operated from Netrokona, Bangladesh."""

    __tablename__ = "shipping_zones"  # type: ignore[assignment]

    name: str = Field(sa_column=Column(String(120), unique=True, nullable=False))
    name_bn: str = Field(sa_column=Column(String(120), nullable=False))
    districts: list[str] = Field(
        default_factory=list,
        sa_column=Column(_JSONB, nullable=False),
    )
    charge: int = Field(sa_column=Column(Integer, nullable=False))
    estimated_days: str = Field(sa_column=Column(String(60), nullable=False))
    estimated_days_bn: str = Field(sa_column=Column(String(60), nullable=False))
    sort_order: int = Field(default=0, sa_column=Column(Integer, nullable=False, default=0))
    is_active: bool = Field(default=True, sa_column=Column(Boolean, nullable=False, default=True))
