"""Database repository for carts and cart items."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.cart.models import Cart, CartItem


async def get_cart_by_user(session: AsyncSession, user_id: UUID) -> Cart | None:
    stmt = select(Cart).where(col(Cart.user_id) == user_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_cart_by_token_hash(session: AsyncSession, token_hash: str) -> Cart | None:
    stmt = select(Cart).where(col(Cart.token_hash) == token_hash)
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_items(session: AsyncSession, cart_id: UUID) -> list[CartItem]:
    stmt = (
        select(CartItem)
        .where(col(CartItem.cart_id) == cart_id)
        .order_by(col(CartItem.created_at).asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def get_item_by_id(
    session: AsyncSession, cart_id: UUID, item_id: UUID
) -> CartItem | None:
    stmt = select(CartItem).where(col(CartItem.id) == item_id, col(CartItem.cart_id) == cart_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_item_by_variant(
    session: AsyncSession, cart_id: UUID, variant_id: UUID
) -> CartItem | None:
    stmt = select(CartItem).where(
        col(CartItem.cart_id) == cart_id,
        col(CartItem.variant_id) == variant_id,
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def clear_cart_items(session: AsyncSession, cart_id: UUID) -> None:
    await session.execute(delete(CartItem).where(col(CartItem.cart_id) == cart_id))
