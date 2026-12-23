"""SQLModel base table mixin (UUIDv7 PK + UTC timestamps) and soft delete mixin."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, func
from sqlmodel import Field, SQLModel

from app.shared.ids import uuid7


def utc_now() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(UTC)


class BaseTable(SQLModel):
    """Base mixin for all database tables: UUIDv7 PK + UTC created_at / updated_at."""

    id: uuid.UUID = Field(
        default_factory=uuid7,
        primary_key=True,
        nullable=False,
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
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


class SoftDeleteMixin(SQLModel):
    """Optional soft-delete mixin for tables such as users and products."""

    deleted_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True, "index": True},
    )

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None
