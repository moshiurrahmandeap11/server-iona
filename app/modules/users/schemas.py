"""Pydantic schemas for the users module."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.users.enums import UserStatus
from app.shared.phone import normalize_bd_phone


def _normalize_optional_phone(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    return normalize_bd_phone(stripped)


class UserProfileResponse(BaseModel):
    """Authenticated user's profile including effective RBAC roles and permissions."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    email_verified_at: datetime | None = None
    full_name: str
    phone: str | None = None
    phone_verified_at: datetime | None = None
    avatar_url: str | None = None
    status: str
    has_password: bool = False
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    is_staff: bool = False
    is_super_admin: bool = False
    last_login_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class UserUpdateRequest(BaseModel):
    """Self-service profile update payload."""

    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    phone: str | None = Field(default=None, max_length=25)
    avatar_url: str | None = Field(default=None, max_length=500)

    @field_validator("full_name", mode="before")
    @classmethod
    def _clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()

    @field_validator("phone", mode="before")
    @classmethod
    def _clean_phone(cls, value: str | None) -> str | None:
        return _normalize_optional_phone(value)


class ChangePasswordRequest(BaseModel):
    """Password change request for authenticated users with an existing password."""

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class AddressCreateRequest(BaseModel):
    """Payload to create a saved delivery address."""

    label: str = Field(default="Home", min_length=1, max_length=60)
    recipient_name: str = Field(min_length=2, max_length=150)
    phone: str = Field(min_length=10, max_length=25)
    division: str = Field(min_length=2, max_length=80)
    district: str = Field(min_length=2, max_length=80)
    area: str = Field(min_length=2, max_length=120)
    address_line: str = Field(min_length=5, max_length=500)
    landmark: str | None = Field(default=None, max_length=255)
    is_default: bool = False

    @field_validator("phone", mode="before")
    @classmethod
    def _validate_phone(cls, value: str) -> str:
        return normalize_bd_phone(value)


class AddressUpdateRequest(BaseModel):
    """Partial update payload for a saved delivery address."""

    label: str | None = Field(default=None, min_length=1, max_length=60)
    recipient_name: str | None = Field(default=None, min_length=2, max_length=150)
    phone: str | None = Field(default=None, min_length=10, max_length=25)
    division: str | None = Field(default=None, min_length=2, max_length=80)
    district: str | None = Field(default=None, min_length=2, max_length=80)
    area: str | None = Field(default=None, min_length=2, max_length=120)
    address_line: str | None = Field(default=None, min_length=5, max_length=500)
    landmark: str | None = Field(default=None, max_length=255)
    is_default: bool | None = None

    @field_validator("phone", mode="before")
    @classmethod
    def _validate_phone(cls, value: str | None) -> str | None:
        return _normalize_optional_phone(value)


class AddressResponse(BaseModel):
    """Saved delivery address response schema."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    label: str
    recipient_name: str
    phone: str
    division: str
    district: str
    area: str
    address_line: str
    landmark: str | None = None
    is_default: bool
    created_at: datetime
    updated_at: datetime


class AdminUserListItem(BaseModel):
    """Admin user directory row."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    full_name: str
    phone: str | None = None
    avatar_url: str | None = None
    status: str
    email_verified_at: datetime | None = None
    roles: list[str] = Field(default_factory=list)
    is_staff: bool = False
    last_login_at: datetime | None = None
    created_at: datetime


class AdminUserDetailResponse(UserProfileResponse):
    """Admin user detail response including saved addresses."""

    perm_ver: int = 1
    deleted_at: datetime | None = None
    addresses: list[AddressResponse] = Field(default_factory=list)


class AdminUserStatusUpdateRequest(BaseModel):
    """Admin request to update a user's status (active / suspended / deleted)."""

    status: UserStatus


class AdminUserRolesUpdateRequest(BaseModel):
    """Admin request to replace a user's assigned role keys."""

    roles: list[str] = Field(default_factory=list)
