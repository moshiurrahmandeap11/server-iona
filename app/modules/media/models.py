"""SQLModel table definitions for the media module."""

from __future__ import annotations

import uuid
from enum import StrEnum

import sqlalchemy as sa
from sqlmodel import Field

from app.shared.base_model import BaseTable


class MediaFolder(StrEnum):
    """Allowed Cloudinary folders for Iona media assets."""

    PRODUCTS = "iona/products"
    CATEGORIES = "iona/categories"
    REVIEWS = "iona/reviews"


class MediaFile(BaseTable, table=True):
    """Stored media metadata backed by Cloudinary."""

    __tablename__ = "media_files"  # type: ignore[assignment]

    provider: str = Field(default="cloudinary", max_length=32, nullable=False)
    public_id: str = Field(
        sa_column=sa.Column(sa.String(255), nullable=False, unique=True, index=True)
    )
    url: str = Field(sa_column=sa.Column(sa.String(1024), nullable=False))
    secure_url: str = Field(sa_column=sa.Column(sa.String(1024), nullable=False))
    format: str = Field(max_length=16, nullable=False)
    mime_type: str = Field(max_length=64, nullable=False)
    size_bytes: int = Field(
        sa_column=sa.Column(
            sa.Integer(),
            sa.CheckConstraint("size_bytes > 0", name="ck_media_files_size_positive"),
            nullable=False,
        )
    )
    width: int = Field(
        sa_column=sa.Column(
            sa.Integer(),
            sa.CheckConstraint("width > 0", name="ck_media_files_width_positive"),
            nullable=False,
        )
    )
    height: int = Field(
        sa_column=sa.Column(
            sa.Integer(),
            sa.CheckConstraint("height > 0", name="ck_media_files_height_positive"),
            nullable=False,
        )
    )
    alt_text: str | None = Field(default=None, max_length=255)
    folder: str = Field(
        sa_column=sa.Column(sa.String(128), nullable=False, index=True)
    )
    uploaded_by: uuid.UUID | None = Field(
        default=None,
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
