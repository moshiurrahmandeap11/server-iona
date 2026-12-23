"""Pydantic schemas for the RBAC module."""

from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

_ROLE_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,59}$")


class PermissionResponse(BaseModel):
    """Permission catalog entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    key: str
    resource: str
    action: str
    description: str | None = None


class RoleResponse(BaseModel):
    """Role summary including permission keys."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    key: str
    name: str
    description: str | None = None
    is_system: bool
    is_staff: bool
    permissions: list[str] = Field(default_factory=list)
    user_count: int = 0
    created_at: datetime
    updated_at: datetime


class RoleCreateRequest(BaseModel):
    """Payload to create a custom role."""

    key: str = Field(min_length=2, max_length=60)
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    is_staff: bool = True
    permissions: list[str] = Field(default_factory=list)

    @field_validator("key", mode="before")
    @classmethod
    def _validate_key(cls, value: str) -> str:
        cleaned = str(value).strip().lower()
        if not _ROLE_KEY_RE.match(cleaned):
            raise ValueError(
                "রোল কী শুধুমাত্র ছোট হাতের ইংরেজি অক্ষর, সংখ্যা ও আন্ডারস্কোর হতে পারবে।"
            )
        return cleaned


class RoleUpdateRequest(BaseModel):
    """Partial update payload for a role's metadata."""

    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    is_staff: bool | None = None


class RolePermissionsUpdateRequest(BaseModel):
    """Payload replacing the complete permission set assigned to a role."""

    permissions: list[str] = Field(default_factory=list)
