"""SQLModel database tables for the users module."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, Column, DateTime, Integer, String
from sqlmodel import Field

from app.modules.users.enums import UserStatus
from app.shared.base_model import BaseTable, SoftDeleteMixin


class User(BaseTable, SoftDeleteMixin, table=True):
    """Registered customer or staff account."""

    __tablename__ = "users"  # type: ignore[assignment]

    email: str = Field(
        sa_column=Column(String(255), unique=True, index=True, nullable=False),
    )
    email_verified_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )
    password_hash: str | None = Field(
        default=None,
        sa_column=Column(String(255), nullable=True),
    )
    full_name: str = Field(
        sa_column=Column(String(150), nullable=False),
    )
    phone: str | None = Field(
        default=None,
        sa_column=Column(String(20), index=True, nullable=True),
    )
    phone_verified_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )
    avatar_url: str | None = Field(
        default=None,
        sa_column=Column(String(500), nullable=True),
    )
    status: str = Field(
        default=UserStatus.ACTIVE.value,
        sa_column=Column(String(20), index=True, nullable=False, default=UserStatus.ACTIVE.value),
    )
    perm_ver: int = Field(
        default=1,
        sa_column=Column(Integer, nullable=False, default=1),
    )
    last_login_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )


class Address(BaseTable, table=True):
    """Saved shipping address belonging to a user."""

    __tablename__ = "addresses"  # type: ignore[assignment]

    user_id: UUID = Field(
        foreign_key="users.id",
        index=True,
        nullable=False,
        ondelete="CASCADE",
    )
    label: str = Field(
        default="Home",
        sa_column=Column(String(60), nullable=False, default="Home"),
    )
    recipient_name: str = Field(
        sa_column=Column(String(150), nullable=False),
    )
    phone: str = Field(
        sa_column=Column(String(20), nullable=False),
    )
    division: str = Field(
        sa_column=Column(String(80), nullable=False),
    )
    district: str = Field(
        sa_column=Column(String(80), nullable=False),
    )
    area: str = Field(
        sa_column=Column(String(120), nullable=False),
    )
    address_line: str = Field(
        sa_column=Column(String(500), nullable=False),
    )
    landmark: str | None = Field(
        default=None,
        sa_column=Column(String(255), nullable=True),
    )
    is_default: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False),
    )
