"""Pydantic schemas for the settings module."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SettingItemRead(BaseModel):
    """Single persisted setting entry for admin views."""

    model_config = ConfigDict(from_attributes=True)

    key: str
    value: Any
    updated_by: uuid.UUID | None = None
    updated_at: datetime | None = None


class PublicSettingsResponse(BaseModel):
    """Publicly safe subset of store settings."""

    settings: dict[str, Any]


class AdminSettingsResponse(BaseModel):
    """Full settings dictionary plus metadata for admin editing."""

    settings: dict[str, Any]
    items: list[SettingItemRead]


class SettingsUpdateRequest(BaseModel):
    """Partial update payload for admin settings PATCH."""

    settings: dict[str, Any] = Field(min_length=1)


class BkashConfig(BaseModel):
    """Typed helper snapshot of bKash Personal configuration."""

    enabled: bool
    number: str
    account_type: str
    instructions_bn: str
    instructions_en: str
