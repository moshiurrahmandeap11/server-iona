"""SQLModel tables for notifications and email_logs."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Text
from sqlmodel import Field

from app.shared.base_model import BaseTable


class Notification(BaseTable, table=True):
    """In-app notification for staff (broadcast when user_id is null)."""

    __tablename__ = "notifications"  # type: ignore[assignment]

    user_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="users.id",
        nullable=True,
        index=True,
    )
    role_key: str | None = Field(
        default=None,
        max_length=50,
        nullable=True,
        index=True,
    )
    type: str = Field(max_length=80, nullable=False, index=True)
    title: str = Field(max_length=255, nullable=False)
    body: str = Field(sa_type=Text(), nullable=False)  # type: ignore[arg-type]
    link: str | None = Field(default=None, max_length=500, nullable=True)
    read_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True, "index": True},
    )


class EmailLog(BaseTable, table=True):
    """Transactional email delivery log (Resend)."""

    __tablename__ = "email_logs"  # type: ignore[assignment]

    to_email: str = Field(max_length=320, nullable=False, index=True)
    template: str = Field(max_length=120, nullable=False, index=True)
    subject: str = Field(max_length=255, nullable=False)
    status: str = Field(
        default="queued",
        max_length=30,
        nullable=False,
        index=True,
    )  # queued | sent | failed
    provider_message_id: str | None = Field(default=None, max_length=120, nullable=True)
    error: str | None = Field(default=None, sa_type=Text(), nullable=True)  # type: ignore[arg-type]
