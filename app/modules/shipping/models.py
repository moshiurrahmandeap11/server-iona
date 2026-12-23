"""SQLModel database tables for manual courier shipments and tracking events."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlmodel import Field

from app.modules.shipping.enums import ShipmentStatus
from app.shared.base_model import BaseTable, utc_now


class Shipment(BaseTable, table=True):
    """Courier-agnostic manual shipment record attached to an order."""

    __tablename__ = "shipments"  # type: ignore[assignment]

    order_id: UUID = Field(
        sa_column=Column(
            ForeignKey("orders.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        ),
    )
    courier_name: str = Field(sa_column=Column(String(100), nullable=False))
    tracking_code: str | None = Field(
        default=None, sa_column=Column(String(120), index=True, nullable=True)
    )
    tracking_url: str | None = Field(
        default=None, sa_column=Column(String(500), nullable=True)
    )
    cod_amount: int = Field(default=0, sa_column=Column(Integer, nullable=False, default=0))
    delivery_fee: int = Field(default=0, sa_column=Column(Integer, nullable=False, default=0))
    status: str = Field(
        default=ShipmentStatus.READY.value,
        sa_column=Column(String(32), index=True, nullable=False),
    )
    shipped_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )
    delivered_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )
    note: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    created_by: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


class ShipmentEvent(BaseTable, table=True):
    """Timeline event on a shipment (source='manual', extensible for courier webhooks later)."""

    __tablename__ = "shipment_events"  # type: ignore[assignment]

    shipment_id: UUID = Field(
        sa_column=Column(
            ForeignKey("shipments.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        ),
    )
    status: str = Field(sa_column=Column(String(32), nullable=False))
    message: str = Field(sa_column=Column(Text, nullable=False))
    source: str = Field(
        default="manual", sa_column=Column(String(32), nullable=False, default="manual")
    )
    occurred_at: datetime = Field(
        default_factory=utc_now,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": False},
    )
    created_by: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
