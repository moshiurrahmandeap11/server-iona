"""Pydantic schemas for the wishlist module."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class WishlistAddRequest(BaseModel):
    """Payload to add a product to the authenticated user's wishlist."""

    product_id: uuid.UUID


class WishlistItemRead(BaseModel):
    """Serialized wishlist item."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    product_id: uuid.UUID
    created_at: datetime


class WishlistListResponse(BaseModel):
    """Customer wishlist collection response."""

    items: list[WishlistItemRead]
    total: int
