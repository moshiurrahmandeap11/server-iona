"""Pydantic v2 request/response schemas for live customer support."""

from __future__ import annotations

import uuid
from datetime import datetime
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.modules.support.enums import SupportThreadStatus
from app.shared.phone import normalize_bd_phone

MAX_SUPPORT_ATTACHMENTS = 5
_ALLOWED_SCHEMES = frozenset({"http", "https"})


def _validate_attachments(urls: list[str] | None) -> list[str]:
    if not urls:
        return []
    cleaned: list[str] = []
    for raw in urls:
        url = str(raw).strip()
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.scheme.lower() not in _ALLOWED_SCHEMES or not parsed.netloc:
            raise ValueError("শুধুমাত্র বৈধ http/https ফাইল লিংক গ্রহণযোগ্য।")
        if url not in cleaned:
            cleaned.append(url[:1024])
    if len(cleaned) > MAX_SUPPORT_ATTACHMENTS:
        raise ValueError(f"সর্বোচ্চ {MAX_SUPPORT_ATTACHMENTS}টি ফাইল সংযুক্ত করা যাবে।")
    return cleaned


class SupportThreadCreate(BaseModel):
    customer_name: str | None = Field(default=None, max_length=150)
    customer_email: EmailStr | None = None
    customer_phone: str | None = Field(default=None, max_length=25)
    subject: str = Field(min_length=2, max_length=200)
    order_number: str | None = Field(default=None, max_length=40)
    message: str = Field(min_length=1, max_length=4000)
    attachments: list[str] = Field(default_factory=list, max_length=MAX_SUPPORT_ATTACHMENTS)

    @field_validator("customer_phone")
    @classmethod
    def _normalize_phone(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return normalize_bd_phone(value)

    @field_validator("attachments")
    @classmethod
    def _check_attachments(cls, value: list[str]) -> list[str]:
        return _validate_attachments(value)


class SupportMessageCreate(BaseModel):
    body: str = Field(min_length=1, max_length=4000)
    attachments: list[str] = Field(default_factory=list, max_length=MAX_SUPPORT_ATTACHMENTS)

    @field_validator("attachments")
    @classmethod
    def _check_attachments(cls, value: list[str]) -> list[str]:
        return _validate_attachments(value)


class SupportThreadAdminUpdate(BaseModel):
    assigned_to: uuid.UUID | None = None
    status: SupportThreadStatus | None = None


class SupportMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    thread_id: uuid.UUID
    sender_type: str
    sender_id: uuid.UUID | None = None
    body: str
    attachments: list[str] = Field(default_factory=list)
    read_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class SupportThreadSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID | None = None
    customer_name: str
    customer_email: str | None = None
    customer_phone: str | None = None
    subject: str
    order_number: str | None = None
    status: str
    assigned_to: uuid.UUID | None = None
    admin_alert_sent_at: datetime | None = None
    last_message_at: datetime
    unread_by_admin: int
    unread_by_customer: int
    created_at: datetime
    updated_at: datetime


class SupportThreadDetail(SupportThreadSummary):
    messages: list[SupportMessageRead] = Field(default_factory=list)
