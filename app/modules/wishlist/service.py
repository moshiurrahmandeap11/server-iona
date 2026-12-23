"""Service layer for customer wishlist with idempotent add and ownership enforcement."""

from __future__ import annotations

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wishlist.exceptions import WishlistItemNotFoundError
from app.modules.wishlist.models import WishlistItem
from app.modules.wishlist.repository import WishlistRepository
from app.modules.wishlist.schemas import WishlistItemRead, WishlistListResponse

_repo = WishlistRepository()


async def list_wishlist(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> WishlistListResponse:
    """Return all wishlist items belonging to `user_id`."""
    rows = await _repo.list_by_user(session, user_id)
    items = [WishlistItemRead.model_validate(row) for row in rows]
    return WishlistListResponse(items=items, total=len(items))


async def add_to_wishlist(
    session: AsyncSession,
    user_id: uuid.UUID,
    product_id: uuid.UUID,
) -> tuple[WishlistItemRead, bool]:
    """Idempotently add a product to `user_id`'s wishlist.

    Returns `(item, created)` where `created` is False if already present.
    """
    existing = await _repo.get_by_user_and_product(session, user_id, product_id)
    if existing is not None:
        return WishlistItemRead.model_validate(existing), False

    item = WishlistItem(user_id=user_id, product_id=product_id)
    try:
        saved = await _repo.add(session, item)
        await session.commit()
        return WishlistItemRead.model_validate(saved), True
    except IntegrityError:
        await session.rollback()
        existing = await _repo.get_by_user_and_product(session, user_id, product_id)
        if existing is not None:
            return WishlistItemRead.model_validate(existing), False
        raise


async def remove_from_wishlist(
    session: AsyncSession,
    user_id: uuid.UUID,
    product_id: uuid.UUID,
) -> None:
    """Remove a product from `user_id`'s wishlist (strictly checks ownership)."""
    existing = await _repo.get_by_user_and_product(session, user_id, product_id)
    if existing is None:
        raise WishlistItemNotFoundError()
    await _repo.delete(session, existing)
    await session.commit()
