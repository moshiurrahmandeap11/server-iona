"""SQLModel database tables for authentication (OAuth accounts, sessions, auth tokens)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import Column, DateTime, ForeignKey, String, UniqueConstraint
from sqlmodel import Field

from app.shared.base_model import BaseTable


class AuthTokenPurpose(StrEnum):
    """Supported one-time auth token purposes."""

    EMAIL_VERIFY = "email_verify"
    PASSWORD_RESET = "password_reset"


class OAuthAccount(BaseTable, table=True):
    """Linked external OAuth identity (e.g. Google)."""

    __tablename__ = "oauth_accounts"  # type: ignore[assignment]
    __table_args__ = (
        UniqueConstraint(
            "provider",
            "provider_account_id",
            name="uq_oauth_accounts_provider_account",
        ),
    )

    user_id: UUID = Field(
        foreign_key="users.id",
        index=True,
        nullable=False,
        ondelete="CASCADE",
    )
    provider: str = Field(
        default="google",
        sa_column=Column(String(32), nullable=False, default="google"),
    )
    provider_account_id: str = Field(
        sa_column=Column(String(255), nullable=False),
    )
    email: str = Field(
        sa_column=Column(String(255), nullable=False),
    )


class Session(BaseTable, table=True):
    """Refresh-token session supporting rotation and family-wide reuse detection."""

    __tablename__ = "sessions"  # type: ignore[assignment]

    user_id: UUID = Field(
        foreign_key="users.id",
        index=True,
        nullable=False,
        ondelete="CASCADE",
    )
    refresh_token_hash: str = Field(
        sa_column=Column(String(128), unique=True, index=True, nullable=False),
    )
    family_id: UUID = Field(
        index=True,
        nullable=False,
    )
    user_agent: str | None = Field(
        default=None,
        sa_column=Column(String(512), nullable=True),
    )
    ip_address: str | None = Field(
        default=None,
        sa_column=Column(String(64), nullable=True),
    )
    expires_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"index": True, "nullable": False},
    )
    revoked_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )
    replaced_by_id: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("sessions.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    last_used_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )


class AuthToken(BaseTable, table=True):
    """One-time opaque token for email verification and password resets."""

    __tablename__ = "auth_tokens"  # type: ignore[assignment]

    user_id: UUID = Field(
        foreign_key="users.id",
        index=True,
        nullable=False,
        ondelete="CASCADE",
    )
    purpose: str = Field(
        sa_column=Column(String(32), index=True, nullable=False),
    )
    token_hash: str = Field(
        sa_column=Column(String(128), unique=True, index=True, nullable=False),
    )
    expires_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"index": True, "nullable": False},
    )
    used_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )
