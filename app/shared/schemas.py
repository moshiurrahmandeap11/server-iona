"""Common API response schemas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class MessageResponse(BaseModel):
    """Simple confirmation response with a localized message."""

    message: str


class ErrorDetail(BaseModel):
    """Inner error structure for all API error responses."""

    code: str
    message: str
    details: Any = None
    request_id: str | None = None


class ErrorResponse(BaseModel):
    """Unified API error envelope."""

    error: ErrorDetail
