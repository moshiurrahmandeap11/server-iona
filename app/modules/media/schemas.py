"""Pydantic schemas for the media module."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.media.cloudinary_client import build_variant_urls
from app.modules.media.models import MediaFile


class MediaVariants(BaseModel):
    """Responsive Cloudinary transformation URLs."""

    thumb: str
    medium: str
    large: str


class MediaSummary(BaseModel):
    """Compact media reference embedded inside catalog responses."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    public_id: str
    secure_url: str
    alt_text: str | None = None
    width: int
    height: int
    variants: MediaVariants

    @classmethod
    def from_model(cls, media: MediaFile) -> MediaSummary:
        variant_map = build_variant_urls(media.public_id, secure_url=media.secure_url)
        return cls(
            id=media.id,
            public_id=media.public_id,
            secure_url=media.secure_url,
            alt_text=media.alt_text,
            width=media.width,
            height=media.height,
            variants=MediaVariants(**variant_map),
        )


class MediaFileResponse(BaseModel):
    """Full media library response schema."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    provider: str
    public_id: str
    url: str
    secure_url: str
    format: str
    mime_type: str
    size_bytes: int
    width: int
    height: int
    alt_text: str | None = None
    folder: str
    uploaded_by: uuid.UUID | None = None
    variants: MediaVariants
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, media: MediaFile) -> MediaFileResponse:
        variant_map = build_variant_urls(media.public_id, secure_url=media.secure_url)
        return cls(
            id=media.id,
            provider=media.provider,
            public_id=media.public_id,
            url=media.url,
            secure_url=media.secure_url,
            format=media.format,
            mime_type=media.mime_type,
            size_bytes=media.size_bytes,
            width=media.width,
            height=media.height,
            alt_text=media.alt_text,
            folder=media.folder,
            uploaded_by=media.uploaded_by,
            variants=MediaVariants(**variant_map),
            created_at=media.created_at,
            updated_at=media.updated_at,
        )


class MediaListFilters(BaseModel):
    """Query filters for the admin media library."""

    folder: str | None = Field(default=None, max_length=128)
    q: str | None = Field(default=None, max_length=120)
