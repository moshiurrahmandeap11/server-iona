"""Pagination parameters and generic response envelopes."""

from __future__ import annotations

import math

from pydantic import BaseModel, Field


class PaginationParams(BaseModel):
    """Offset-based pagination query parameters."""

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    @property
    def limit(self) -> int:
        return self.page_size


class Page[T](BaseModel):
    """Standard offset-paginated response envelope."""

    items: list[T]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total_pages: int = Field(ge=0)
    has_next: bool
    has_prev: bool

    @classmethod
    def create(cls, *, items: list[T], total: int, page: int, page_size: int) -> Page[T]:
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return cls(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_prev=page > 1 and total_pages > 0,
        )


class CursorPage[T](BaseModel):
    """Cursor-paginated response envelope for feeds, chats, and logs."""

    items: list[T]
    next_cursor: str | None = None
    has_more: bool = False
