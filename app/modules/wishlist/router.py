"""Customer router for /me/wishlist."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, get_current_user
from app.modules.wishlist.schemas import (
    WishlistAddRequest,
    WishlistItemRead,
    WishlistListResponse,
)
from app.modules.wishlist.service import (
    add_to_wishlist,
    list_wishlist,
    remove_from_wishlist,
)

router = APIRouter(prefix="/me/wishlist", tags=["wishlist"])


@router.get(
    "",
    response_model=WishlistListResponse,
    operation_id="get_my_wishlist",
    summary="List authenticated customer's wishlist items",
)
async def get_my_wishlist(
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> WishlistListResponse:
    return await list_wishlist(session, current_user.id)


@router.post(
    "",
    response_model=WishlistItemRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="add_to_my_wishlist",
    summary="Idempotently add a product to wishlist",
)
async def add_to_my_wishlist(
    payload: WishlistAddRequest,
    response: Response,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> WishlistItemRead:
    item, created = await add_to_wishlist(session, current_user.id, payload.product_id)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return item


@router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="remove_from_my_wishlist",
    summary="Remove a product from wishlist",
)
async def remove_from_my_wishlist(
    product_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await remove_from_wishlist(session, current_user.id, product_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
