"""Domain exceptions for the wishlist module."""

from __future__ import annotations

from app.core.exceptions import NotFoundError


class WishlistItemNotFoundError(NotFoundError):
    default_code = "WISHLIST_ITEM_NOT_FOUND"
    default_message = "পণ্যটি আপনার উইশলিস্টে পাওয়া যায়নি।"
