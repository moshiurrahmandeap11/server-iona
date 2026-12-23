"""SQLModel database tables for the RBAC module."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, String, func
from sqlmodel import Field, SQLModel

from app.shared.base_model import BaseTable, utc_now


class Role(BaseTable, table=True):
    """Named permission bundle. Users without any role are regular customers."""

    __tablename__ = "roles"  # type: ignore[assignment]

    key: str = Field(
        sa_column=Column(String(60), unique=True, index=True, nullable=False),
    )
    name: str = Field(
        sa_column=Column(String(120), nullable=False),
    )
    description: str | None = Field(
        default=None,
        sa_column=Column(String(500), nullable=True),
    )
    is_system: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False),
    )
    is_staff: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, default=True),
    )


class Permission(BaseTable, table=True):
    """Atomic authorization capability in `<resource>:<action>` format."""

    __tablename__ = "permissions"  # type: ignore[assignment]

    key: str = Field(
        sa_column=Column(String(80), unique=True, index=True, nullable=False),
    )
    resource: str = Field(
        sa_column=Column(String(40), index=True, nullable=False),
    )
    action: str = Field(
        sa_column=Column(String(40), nullable=False),
    )
    description: str | None = Field(
        default=None,
        sa_column=Column(String(500), nullable=True),
    )


class RolePermission(SQLModel, table=True):
    """Many-to-many link between roles and permissions."""

    __tablename__ = "role_permissions"  # type: ignore[assignment]

    role_id: UUID = Field(
        sa_column=Column(
            ForeignKey("roles.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
    )
    permission_id: UUID = Field(
        sa_column=Column(
            ForeignKey("permissions.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )


class UserRole(SQLModel, table=True):
    """Many-to-many assignment between users and roles (staff can also shop as customers)."""

    __tablename__ = "user_roles"  # type: ignore[assignment]

    user_id: UUID = Field(
        sa_column=Column(
            ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
            index=True,
        ),
    )
    role_id: UUID = Field(
        sa_column=Column(
            ForeignKey("roles.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
            index=True,
        ),
    )
    assigned_by: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    assigned_at: datetime = Field(
        default_factory=utc_now,
        sa_type=DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )
