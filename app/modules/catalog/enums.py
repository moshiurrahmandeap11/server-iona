"""Enumerations for the catalog module."""

from __future__ import annotations

from enum import StrEnum

from app.shared.enums import ProductStatus


class ProductSort(StrEnum):
    """Supported catalog product sort options."""

    NEWEST = "newest"
    PRICE_ASC = "price_asc"
    PRICE_DESC = "price_desc"
    POPULAR = "popular"


class BulkProductAction(StrEnum):
    """Supported bulk administrative product actions."""

    PUBLISH = "publish"
    UNPUBLISH = "unpublish"
    ARCHIVE = "archive"
    FEATURE = "feature"
    UNFEATURE = "unfeature"
    DELETE = "delete"


__all__ = ["BulkProductAction", "ProductSort", "ProductStatus"]
