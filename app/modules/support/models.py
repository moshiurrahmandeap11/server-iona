"""SQLModel table definitions for live customer support threads and messages."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field

from app.modules.support.enums import SupportSenderType, SupportThreadStatus
from app.shared.base_model import BaseTable, utc_now


def _json_array_type() -> sa.JSON:
    return sa.JSON().with_variant(JSONB(), "postgresql")


class SupportThread(BaseTable, table=True):
    """Customer support conversation thread (supports both guests and logged-in users)."""

    __tablename__ = "support_threads"  # type: ignore[assignment]
    __table_args__ = (
        sa.CheckConstraint("unread_by_admin >= 0", name="ck_support_threads_unread_admin_nonneg"),
        sa.CheckConstraint(
            "unread_by_customer >= 0", name="ck_support_threads_unread_customer_nonneg"
        ),
    )

    user_id: uuid.UUID | None = Field(
        default=None,
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    guest_token_hash: str | None = Field(
        default=None,
        sa_column=sa.Column(sa.String(64), nullable=True, index=True),
    )
    customer_name: str = Field(max_length=150, nullable=False)
    customer_email: str | None = Field(default=None, max_length=255)
    customer_phone: str | None = Field(
        default=None,
        sa_column=sa.Column(sa.String(20), nullable=True, index=True),
    )
    subject: str = Field(max_length=200, nullable=False)
    order_number: str | None = Field(
        default=None,
        sa_column=sa.Column(sa.String(40), nullable=True, index=True),
    )
    status: str = Field(
        default=SupportThreadStatus.OPEN.value,
        sa_column=sa.Column(
            sa.String(32),
            nullable=False,
            default=SupportThreadStatus.OPEN.value,
            index=True,
        ),
    )
    assigned_to: uuid.UUID | None = Field(
        default=None,
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    admin_alert_sent_at: datetime | None = Field(
        default=None,
        sa_type=sa.DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )
    last_message_at: datetime = Field(
        default_factory=utc_now,
        sa_type=sa.DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": False, "index": True},
    )
    unread_by_admin: int = Field(default=0, nullable=False)
    unread_by_customer: int = Field(default=0, nullable=False)


class SupportMessage(BaseTable, table=True):
    """Individual message within a support conversation thread."""

    __tablename__ = "support_messages"  # type: ignore[assignment]

    thread_id: uuid.UUID = Field(
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("support_threads.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    sender_type: str = Field(
        default=SupportSenderType.CUSTOMER.value,
        sa_column=sa.Column(sa.String(20), nullable=False, index=True),
    )
    sender_id: uuid.UUID | None = Field(
        default=None,
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    body: str = Field(sa_column=sa.Column(sa.Text(), nullable=False))
    attachments: list[str] = Field(
        default_factory=list,
        sa_column=sa.Column(_json_array_type(), nullable=False, default=list),
    )
    read_at: datetime | None = Field(
        default=None,
        sa_type=sa.DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )
