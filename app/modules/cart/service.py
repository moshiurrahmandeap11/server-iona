"""Shopping cart service with live catalog pricing, guest cookies, and cart merge."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import generate_opaque_token, hash_token
from app.modules.cart import repository as cart_repo
from app.modules.cart.exceptions import (
    CartInsufficientStockError,
    CartItemNotFoundError,
    CartVariantUnavailableError,
)
from app.modules.cart.models import Cart, CartItem
from app.modules.cart.schemas import (
    CartItemAddRequest,
    CartItemRead,
    CartItemUpdateRequest,
    CartResponse,
)
from app.modules.catalog.service import CatalogService
from app.modules.coupons.exceptions import CouponInvalidError
from app.modules.coupons.schemas import CouponLineItem
from app.modules.coupons.service import validate_and_calculate
from app.shared.base_model import utc_now

CART_TTL_DAYS = 30
MAX_ITEM_QUANTITY = 10

_catalog_service = CatalogService()


def _new_guest_expiry():
    return utc_now() + timedelta(days=CART_TTL_DAYS)


async def get_existing_cart(
    session: AsyncSession,
    *,
    user_id: UUID | None,
    guest_token: str | None,
) -> Cart | None:
    if user_id is not None:
        return await cart_repo.get_cart_by_user(session, user_id)
    if guest_token:
        return await cart_repo.get_cart_by_token_hash(session, hash_token(guest_token))
    return None


async def get_or_create_cart(
    session: AsyncSession,
    *,
    user_id: UUID | None,
    guest_token: str | None,
) -> tuple[Cart, str | None]:
    """Return (cart, new_guest_token_to_set_cookie_or_None)."""
    if user_id is not None:
        cart = await cart_repo.get_cart_by_user(session, user_id)
        if cart is None:
            cart = Cart(user_id=user_id, expires_at=_new_guest_expiry())
            session.add(cart)
            await session.flush()
        return cart, None

    if guest_token:
        cart = await cart_repo.get_cart_by_token_hash(session, hash_token(guest_token))
        if cart is not None:
            return cart, None

    raw_token = generate_opaque_token(32)
    cart = Cart(token_hash=hash_token(raw_token), expires_at=_new_guest_expiry())
    session.add(cart)
    await session.flush()
    return cart, raw_token


async def build_cart_response(
    session: AsyncSession,
    cart: Cart | None,
    *,
    user_id: UUID | None = None,
) -> CartResponse:
    if cart is None:
        return CartResponse()

    raw_items = await cart_repo.list_items(session, cart.id)
    items: list[CartItemRead] = []
    subtotal = 0
    coupon_items: list[CouponLineItem] = []

    for row in raw_items:
        snap = await _catalog_service.get_variant_for_order(session, row.variant_id, lock=False)
        if snap is None or not snap.is_active or snap.product_status != "active":
            continue
        line_total = snap.unit_price * row.quantity
        subtotal += line_total
        coupon_items.append(CouponLineItem(product_id=snap.product_id, line_total=line_total))
        items.append(
            CartItemRead(
                id=row.id,
                variant_id=row.variant_id,
                product_id=snap.product_id,
                product_name=snap.product_name,
                product_name_bn=snap.product_name_bn,
                slug=snap.slug,
                variant_title=snap.variant_title,
                sku=snap.sku,
                image_url=snap.image_url,
                unit_price=snap.unit_price,
                compare_at_price=snap.compare_at_price,
                quantity=row.quantity,
                line_total=line_total,
                available_stock=snap.available_stock,
                allow_backorder=snap.allow_backorder,
            )
        )

    discount_total = 0
    free_delivery = False
    coupon_error: str | None = None
    if cart.coupon_code and subtotal > 0:
        try:
            calc = await validate_and_calculate(
                session,
                code=cart.coupon_code,
                subtotal=subtotal,
                user_id=user_id,
                items=coupon_items,
            )
            discount_total = calc.discount_amount
            free_delivery = calc.free_delivery
        except CouponInvalidError as exc:
            coupon_error = exc.message

    return CartResponse(
        id=cart.id,
        items=items,
        item_count=sum(i.quantity for i in items),
        subtotal=subtotal,
        coupon_code=cart.coupon_code,
        discount_total=discount_total,
        free_delivery=free_delivery,
        coupon_error=coupon_error,
    )


async def add_item(
    session: AsyncSession,
    *,
    user_id: UUID | None,
    guest_token: str | None,
    payload: CartItemAddRequest,
) -> tuple[CartResponse, str | None]:
    snap = await _catalog_service.get_variant_for_order(session, payload.variant_id, lock=False)
    if snap is None or not snap.is_active or snap.product_status != "active":
        raise CartVariantUnavailableError()

    cart, new_guest_token = await get_or_create_cart(
        session, user_id=user_id, guest_token=guest_token
    )
    existing = await cart_repo.get_item_by_variant(session, cart.id, payload.variant_id)
    target_qty = (existing.quantity if existing else 0) + payload.quantity
    if target_qty > MAX_ITEM_QUANTITY:
        target_qty = MAX_ITEM_QUANTITY

    if not snap.allow_backorder and snap.available_stock < target_qty:
        raise CartInsufficientStockError(
            details={"available": max(0, snap.available_stock), "requested": target_qty}
        )

    if existing is None:
        session.add(CartItem(cart_id=cart.id, variant_id=payload.variant_id, quantity=target_qty))
    else:
        existing.quantity = target_qty
        existing.updated_at = utc_now()
        session.add(existing)

    cart.expires_at = _new_guest_expiry()
    cart.updated_at = utc_now()
    session.add(cart)
    await session.commit()
    resp = await build_cart_response(session, cart, user_id=user_id)
    return resp, new_guest_token


async def update_item(
    session: AsyncSession,
    *,
    user_id: UUID | None,
    guest_token: str | None,
    item_id: UUID,
    payload: CartItemUpdateRequest,
) -> CartResponse:
    cart = await get_existing_cart(session, user_id=user_id, guest_token=guest_token)
    if cart is None:
        raise CartItemNotFoundError()
    item = await cart_repo.get_item_by_id(session, cart.id, item_id)
    if item is None:
        raise CartItemNotFoundError()

    snap = await _catalog_service.get_variant_for_order(session, item.variant_id, lock=False)
    if snap is None or not snap.is_active or snap.product_status != "active":
        raise CartVariantUnavailableError()
    if not snap.allow_backorder and snap.available_stock < payload.quantity:
        raise CartInsufficientStockError(
            details={"available": max(0, snap.available_stock), "requested": payload.quantity}
        )

    item.quantity = payload.quantity
    item.updated_at = utc_now()
    session.add(item)
    await session.commit()
    return await build_cart_response(session, cart, user_id=user_id)


async def remove_item(
    session: AsyncSession,
    *,
    user_id: UUID | None,
    guest_token: str | None,
    item_id: UUID,
) -> CartResponse:
    cart = await get_existing_cart(session, user_id=user_id, guest_token=guest_token)
    if cart is None:
        raise CartItemNotFoundError()
    item = await cart_repo.get_item_by_id(session, cart.id, item_id)
    if item is None:
        raise CartItemNotFoundError()
    await session.delete(item)
    await session.commit()
    return await build_cart_response(session, cart, user_id=user_id)


async def apply_coupon(
    session: AsyncSession,
    *,
    user_id: UUID | None,
    guest_token: str | None,
    code: str,
) -> CartResponse:
    cart = await get_existing_cart(session, user_id=user_id, guest_token=guest_token)
    if cart is None:
        raise CartItemNotFoundError("কার্টটি খালি। প্রথমে পণ্য যোগ করুন।")
    current = await build_cart_response(session, cart, user_id=user_id)
    coupon_items = [
        CouponLineItem(product_id=i.product_id, line_total=i.line_total)
        for i in current.items
    ]
    await validate_and_calculate(
        session,
        code=code,
        subtotal=current.subtotal,
        user_id=user_id,
        items=coupon_items,
    )
    cart.coupon_code = code.strip().upper()
    cart.updated_at = utc_now()
    session.add(cart)
    await session.commit()
    return await build_cart_response(session, cart, user_id=user_id)


async def remove_coupon(
    session: AsyncSession, *, user_id: UUID | None, guest_token: str | None
) -> CartResponse:
    cart = await get_existing_cart(session, user_id=user_id, guest_token=guest_token)
    if cart is None:
        return CartResponse()
    cart.coupon_code = None
    cart.updated_at = utc_now()
    session.add(cart)
    await session.commit()
    return await build_cart_response(session, cart, user_id=user_id)


async def merge_guest_cart(
    session: AsyncSession, *, user_id: UUID, guest_token: str | None
) -> Cart | None:
    """Merge a guest cookie cart into an authenticated user's cart on login."""
    if not guest_token:
        return await cart_repo.get_cart_by_user(session, user_id)

    guest_cart = await cart_repo.get_cart_by_token_hash(session, hash_token(guest_token))
    if guest_cart is None:
        return await cart_repo.get_cart_by_user(session, user_id)

    user_cart = await cart_repo.get_cart_by_user(session, user_id)
    if user_cart is None:
        guest_cart.user_id = user_id
        guest_cart.token_hash = None
        guest_cart.expires_at = _new_guest_expiry()
        session.add(guest_cart)
        await session.commit()
        await session.refresh(guest_cart)
        return guest_cart

    guest_items = await cart_repo.list_items(session, guest_cart.id)
    user_items = {i.variant_id: i for i in await cart_repo.list_items(session, user_cart.id)}
    for g_item in guest_items:
        existing = user_items.get(g_item.variant_id)
        if existing is None:
            session.add(
                CartItem(
                    cart_id=user_cart.id,
                    variant_id=g_item.variant_id,
                    quantity=min(MAX_ITEM_QUANTITY, g_item.quantity),
                )
            )
        else:
            existing.quantity = min(MAX_ITEM_QUANTITY, existing.quantity + g_item.quantity)
            session.add(existing)

    if not user_cart.coupon_code and guest_cart.coupon_code:
        user_cart.coupon_code = guest_cart.coupon_code
        session.add(user_cart)

    await session.delete(guest_cart)
    await session.commit()
    await session.refresh(user_cart)
    return user_cart


async def clear_cart(session: AsyncSession, cart: Cart) -> None:
    """Remove all items and clear coupon from a cart (flushes, does NOT commit)."""
    await cart_repo.clear_cart_items(session, cart.id)
    cart.coupon_code = None
    cart.updated_at = utc_now()
    session.add(cart)
    await session.flush()
