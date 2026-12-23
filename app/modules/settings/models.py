"""SQLModel table for site_settings."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import Column, DateTime, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.shared.base_model import utc_now

JSON_TYPE = sa.JSON().with_variant(JSONB(), "postgresql")


class SiteSetting(SQLModel, table=True):
    """Dynamic store & operational settings persisted as JSONB."""

    __tablename__ = "site_settings"  # type: ignore[assignment]

    key: str = Field(primary_key=True, max_length=120, nullable=False)
    value: Any = Field(sa_column=Column(JSON_TYPE, nullable=False))
    updated_by: uuid.UUID | None = Field(
        default=None,
        foreign_key="users.id",
        nullable=True,
    )
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={
            "server_default": func.now(),
            "onupdate": func.now(),
            "nullable": False,
        },
    )
