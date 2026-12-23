"""Pydantic schemas for the notifications module."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, computed_field


class NotificationRead(BaseModel):
    """Serialized admin in-app notification."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID | None = None
    role_key: str | None = None
    type: str
    title: str
    body: str
    link: str | None = None
    read_at: datetime | None = None
    created_at: datetime

    @computed_field
    @property
    def is_read(self) -> bool:
        return self.read_at is not None


class UnreadCountResponse(BaseModel):
    """Unread notification count response."""

    unread_count: int


class MarkAllReadResponse(BaseModel):
    """Count of notifications marked read."""

    updated_count: int


class EmailLogRead(BaseModel):
    """Serialized email delivery log entry."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    to_email: str
    template: str
    subject: str
    status: str
    provider_message_id: str | None = None
    error: str | None = None
    created_at: datetime
