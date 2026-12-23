"""Append-only SQLModel table for audit_logs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import Column, DateTime, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.shared.base_model import utc_now
from app.shared.ids import uuid7

JSON_TYPE = sa.JSON().with_variant(JSONB(), "postgresql")


class AuditLog(SQLModel, table=True):
    """Immutable append-only audit trail entry."""

    __tablename__ = "audit_logs"  # type: ignore[assignment]

    id: uuid.UUID = Field(
        default_factory=uuid7,
        primary_key=True,
        nullable=False,
    )
    actor_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="users.id",
        nullable=True,
        index=True,
    )
    action: str = Field(max_length=120, nullable=False, index=True)
    entity_type: str = Field(max_length=80, nullable=False, index=True)
    entity_id: str | None = Field(default=None, max_length=120, nullable=True, index=True)
    before: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSON_TYPE, nullable=True),
    )
    after: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSON_TYPE, nullable=True),
    )
    ip_address: str | None = Field(default=None, max_length=64, nullable=True)
    user_agent: str | None = Field(default=None, sa_type=Text(), nullable=True)  # type: ignore[arg-type]
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"server_default": func.now(), "nullable": False, "index": True},
    )
