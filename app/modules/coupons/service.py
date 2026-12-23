"""Coupon calculation, validation, locked redemption, and admin CRUD service."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.coupons.enums import CouponAppliesTo, CouponDiscountType
from app.modules.coupons.exceptions import (
    CouponCodeExistsError,
    CouponInvalidError,
    CouponNotFoundError,
    CouponValidationError,
)
from app.modules.coupons.models import Coupon, CouponUsage
from app.modules.coupons.repository import CouponRepository
from app.modules.coupons.schemas import (
    CouponCalculation,
    CouponCreateRequest,
    CouponLineItem,
    CouponRead,
    CouponUpdateRequest,
    CouponUsageRead,
    CouponValidateRequest,
    CouponValidateResponse,
)
from app.shared.base_model import utc_now
from app.shared.money import assert_poisha
from app.shared.pagination import Page
from app.shared.phone import normalize_bd_phone

_repo = CouponRepository()


def _validate_coupon_rules(
    *,
    discount_type: str,
    discount_value: int,
    applies_to: str,
    category_ids: Sequence[str],
    product_ids: Sequence[str],
    starts_at: datetime,
    expires_at: datetime,
) -> None:
    if expires_at <= starts_at:
        raise CouponValidationError("কুপনের মেয়াদ শেষের সময় শুরুর সময়ের পরে হতে হবে।")

    if discount_type == CouponDiscountType.PERCENTAGE.value:
        if discount_value < 1 or discount_value > 100:
            raise CouponValidationError("শতকরা ছাড়ের মান অবশ্যই ১ থেকে ১০০ এর মধ্যে হতে হবে।")
    elif discount_type == CouponDiscountType.FIXED.value:
        if discount_value <= 0:
            raise CouponValidationError("নির্দিষ্ট ছাড়ের মান অবশ্যই শূন্যের বেশি হতে হবে।")
    elif discount_type == CouponDiscountType.FREE_DELIVERY.value:
        if discount_value != 0:
            raise CouponValidationError(
                "free_delivery কুপনের ক্ষেত্রে discount_value অবশ্যই 0 হতে হবে।"
            )
    else:
        raise CouponValidationError("অবৈধ কুপন ছাড়ের ধরন।")

    if applies_to == CouponAppliesTo.CATEGORIES.value and not category_ids:
        raise CouponValidationError("categories স্কোপের জন্য অন্তত একটি category_id দিন।")
    if applies_to == CouponAppliesTo.PRODUCTS.value and not product_ids:
        raise CouponValidationError("products স্কোপের জন্য অন্তত একটি product_id দিন।")


def _compute_eligible_subtotal(
    coupon: Coupon,
    *,
    subtotal: int,
    items: Sequence[CouponLineItem],
) -> int:
    if coupon.applies_to == CouponAppliesTo.ALL.value:
        return subtotal

    if coupon.applies_to == CouponAppliesTo.CATEGORIES.value:
        allowed_cats = {str(cid) for cid in (coupon.category_ids or [])}
        return sum(
            assert_poisha(item.line_total)
            for item in items
            if item.category_id is not None and str(item.category_id) in allowed_cats
        )

    if coupon.applies_to == CouponAppliesTo.PRODUCTS.value:
        allowed_prods = {str(pid) for pid in (coupon.product_ids or [])}
        return sum(
            assert_poisha(item.line_total)
            for item in items
            if str(item.product_id) in allowed_prods
        )

    return 0


def calculate_coupon_discount(
    coupon: Coupon,
    *,
    subtotal: int,
    delivery_charge: int = 0,
    items: Sequence[CouponLineItem] = (),
) -> CouponCalculation:
    """Pure integer-poisha discount calculation helper reusable by checkout.

    - `free_delivery` zeroes `delivery_charge` without affecting `subtotal`.
    - `percentage` and `fixed` apply strictly to the eligible subtotal, respect
      `max_discount_amount`, and never exceed the eligible subtotal.
    """
    safe_subtotal = assert_poisha(subtotal)
    safe_delivery = assert_poisha(delivery_charge)
    eligible = _compute_eligible_subtotal(coupon, subtotal=safe_subtotal, items=items)

    discount_amount = 0
    delivery_discount = 0
    free_delivery = False

    if coupon.discount_type == CouponDiscountType.FREE_DELIVERY.value:
        free_delivery = True
        delivery_discount = safe_delivery
    elif coupon.discount_type == CouponDiscountType.FIXED.value:
        discount_amount = min(int(coupon.discount_value), eligible)
    elif coupon.discount_type == CouponDiscountType.PERCENTAGE.value:
        raw_discount = (eligible * int(coupon.discount_value)) // 100
        if coupon.max_discount_amount is not None:
            raw_discount = min(raw_discount, int(coupon.max_discount_amount))
        discount_amount = min(raw_discount, eligible)

    return CouponCalculation(
        coupon_id=coupon.id,
        code=coupon.code,
        discount_type=coupon.discount_type,
        eligible_subtotal=eligible,
        discount_amount=discount_amount,
        delivery_discount=delivery_discount,
        free_delivery=free_delivery,
    )


def _normalize_optional_phone(phone: str | None) -> str | None:
    if not phone or not phone.strip():
        return None
    try:
        return normalize_bd_phone(phone)
    except ValueError as exc:
        raise CouponInvalidError(str(exc), code="INVALID_PHONE") from exc


def _check_coupon_eligibility(
    coupon: Coupon,
    *,
    now: datetime,
    subtotal: int,
    eligible_subtotal: int,
    user_usage_count: int,
) -> None:
    if not coupon.is_active:
        raise CouponInvalidError("এই কুপন কোডটি বর্তমানে বন্ধ রয়েছে।", code="COUPON_INACTIVE")

    if now < coupon.starts_at:
        raise CouponInvalidError("এই কুপন কোডটি এখনো চালু হয়নি।", code="COUPON_NOT_STARTED")
    if now > coupon.expires_at:
        raise CouponInvalidError("এই কুপন কোডটির মেয়াদ শেষ হয়ে গেছে।", code="COUPON_EXPIRED")

    if subtotal < coupon.min_order_amount:
        raise CouponInvalidError(
            "এই কুপনটি ব্যবহারের জন্য ন্যূনতম অর্ডার পরিমাণ পূরণ হয়নি।",
            code="COUPON_MIN_ORDER_NOT_MET",
            details={"min_order_amount": coupon.min_order_amount, "subtotal": subtotal},
        )

    if coupon.usage_limit_total is not None and coupon.usage_count >= coupon.usage_limit_total:
        raise CouponInvalidError(
            "এই কুপন কোডটির ব্যবহারের সর্বোচ্চ সীমা শেষ হয়ে গেছে।",
            code="COUPON_USAGE_LIMIT_REACHED",
        )

    if (
        coupon.usage_limit_per_user is not None
        and user_usage_count >= coupon.usage_limit_per_user
    ):
        raise CouponInvalidError(
            "আপনি ইতিমধ্যে এই কুপন কোডটি সর্বোচ্চ সংখ্যকবার ব্যবহার করেছেন।",
            code="COUPON_USER_LIMIT_REACHED",
        )

    if coupon.applies_to != CouponAppliesTo.ALL.value and eligible_subtotal <= 0:
        raise CouponInvalidError(
            "আপনার কার্টের কোনো পণ্য এই কুপনের আওতাভুক্ত নয়।",
            code="COUPON_NOT_APPLICABLE_TO_ITEMS",
        )


async def validate_and_calculate(
    session: AsyncSession,
    *,
    code: str,
    subtotal: int,
    delivery_charge: int = 0,
    user_id: uuid.UUID | None = None,
    phone: str | None = None,
    items: Sequence[CouponLineItem] = (),
    now: datetime | None = None,
) -> CouponCalculation:
    """Validate a coupon without locking/consuming it and return calculated discount."""
    normalized_code = code.strip().upper()
    coupon = await _repo.get_by_code(session, normalized_code)
    if coupon is None:
        raise CouponInvalidError("কুপন কোডটি সঠিক নয়।", code="COUPON_NOT_FOUND")

    normalized_phone = _normalize_optional_phone(phone)
    calc = calculate_coupon_discount(
        coupon,
        subtotal=subtotal,
        delivery_charge=delivery_charge,
        items=items,
    )
    user_usages = 0
    if coupon.usage_limit_per_user is not None:
        user_usages = await _repo.count_user_usages(
            session,
            coupon.id,
            user_id=user_id,
            phone=normalized_phone,
        )

    _check_coupon_eligibility(
        coupon,
        now=now or utc_now(),
        subtotal=subtotal,
        eligible_subtotal=calc.eligible_subtotal,
        user_usage_count=user_usages,
    )
    return calc


async def consume_coupon_locked(
    session: AsyncSession,
    *,
    code: str,
    subtotal: int,
    delivery_charge: int = 0,
    order_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    phone: str,
    items: Sequence[CouponLineItem] = (),
    now: datetime | None = None,
) -> tuple[CouponCalculation, CouponUsage]:
    """Row-lock coupon, validate limits, increment usage_count, and log usage.

    Flushes without committing so checkout remains atomic.
    """
    normalized_code = code.strip().upper()
    normalized_phone = normalize_bd_phone(phone)

    coupon = await _repo.get_by_code_for_update(session, normalized_code)
    if coupon is None:
        raise CouponInvalidError("কুপন কোডটি সঠিক নয়।", code="COUPON_NOT_FOUND")

    calc = calculate_coupon_discount(
        coupon,
        subtotal=subtotal,
        delivery_charge=delivery_charge,
        items=items,
    )
    user_usages = 0
    if coupon.usage_limit_per_user is not None:
        user_usages = await _repo.count_user_usages(
            session,
            coupon.id,
            user_id=user_id,
            phone=normalized_phone,
        )

    ref_time = now or utc_now()
    _check_coupon_eligibility(
        coupon,
        now=ref_time,
        subtotal=subtotal,
        eligible_subtotal=calc.eligible_subtotal,
        user_usage_count=user_usages,
    )

    coupon.usage_count += 1
    await _repo.update(session, coupon)

    usage = await _repo.create_usage(
        session,
        CouponUsage(
            coupon_id=coupon.id,
            order_id=order_id,
            user_id=user_id,
            customer_phone=normalized_phone,
            discount_applied=calc.total_savings,
            used_at=ref_time,
        ),
    )
    return calc, usage


async def release_coupon_usage(
    session: AsyncSession,
    *,
    order_id: uuid.UUID,
) -> int:
    """Decrement coupon usage_count and remove usage record(s) when an order is cancelled.

    Flushes without committing so cancellation remains atomic.
    """
    usages = await _repo.list_usages_by_order(session, order_id)
    if not usages:
        return 0

    released = 0
    for usage in usages:
        coupon = await _repo.get_by_id_for_update(session, usage.coupon_id)
        if coupon is not None and coupon.usage_count > 0:
            coupon.usage_count -= 1
            await _repo.update(session, coupon)
        await _repo.delete_usage(session, usage)
        released += 1
    return released


async def validate_coupon_public(
    session: AsyncSession,
    payload: CouponValidateRequest,
    *,
    user_id: uuid.UUID | None = None,
) -> CouponValidateResponse:
    """Public endpoint helper returning structured validity result."""
    try:
        calc = await validate_and_calculate(
            session,
            code=payload.code,
            subtotal=payload.subtotal,
            delivery_charge=payload.delivery_charge,
            user_id=user_id,
            phone=payload.phone,
            items=payload.items,
        )
        return CouponValidateResponse(
            valid=True,
            code=calc.code,
            coupon_id=calc.coupon_id,
            discount_type=calc.discount_type,
            discount_amount=calc.discount_amount,
            delivery_discount=calc.delivery_discount,
            free_delivery=calc.free_delivery,
            eligible_subtotal=calc.eligible_subtotal,
            message="কুপন কোডটি সফলভাবে প্রযোজ্য হয়েছে।",
        )
    except CouponInvalidError as exc:
        return CouponValidateResponse(
            valid=False,
            code=payload.code,
            message=exc.message,
        )


# ---------------------------------------------------------------------------
# Admin CRUD operations
# ---------------------------------------------------------------------------


async def create_coupon(
    session: AsyncSession,
    payload: CouponCreateRequest,
    *,
    created_by: uuid.UUID | None = None,
) -> CouponRead:
    _validate_coupon_rules(
        discount_type=payload.discount_type.value,
        discount_value=payload.discount_value,
        applies_to=payload.applies_to.value,
        category_ids=payload.category_ids,
        product_ids=payload.product_ids,
        starts_at=payload.starts_at,
        expires_at=payload.expires_at,
    )
    if await _repo.get_by_code(session, payload.code) is not None:
        raise CouponCodeExistsError()

    coupon = Coupon(
        code=payload.code,
        title=payload.title.strip(),
        title_bn=payload.title_bn.strip(),
        description=payload.description,
        discount_type=payload.discount_type.value,
        discount_value=payload.discount_value,
        max_discount_amount=payload.max_discount_amount,
        min_order_amount=payload.min_order_amount,
        usage_limit_total=payload.usage_limit_total,
        usage_limit_per_user=payload.usage_limit_per_user,
        applies_to=payload.applies_to.value,
        category_ids=list(payload.category_ids),
        product_ids=list(payload.product_ids),
        starts_at=payload.starts_at,
        expires_at=payload.expires_at,
        is_active=payload.is_active,
        created_by=created_by,
    )
    saved = await _repo.create(session, coupon)
    await session.commit()
    await session.refresh(saved)
    return CouponRead.model_validate(saved)


async def list_coupons(
    session: AsyncSession,
    *,
    is_active: bool | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[CouponRead]:
    offset = (page - 1) * page_size
    rows, total = await _repo.list_coupons(
        session,
        is_active=is_active,
        search=search,
        offset=offset,
        limit=page_size,
    )
    items = [CouponRead.model_validate(row) for row in rows]
    return Page.create(items=items, total=total, page=page, page_size=page_size)


async def get_coupon(session: AsyncSession, coupon_id: uuid.UUID) -> CouponRead:
    coupon = await _repo.get_by_id(session, coupon_id)
    if coupon is None:
        raise CouponNotFoundError()
    return CouponRead.model_validate(coupon)


async def update_coupon(
    session: AsyncSession,
    coupon_id: uuid.UUID,
    payload: CouponUpdateRequest,
) -> CouponRead:
    coupon = await _repo.get_by_id(session, coupon_id)
    if coupon is None:
        raise CouponNotFoundError()

    updates = payload.model_dump(exclude_unset=True)
    if "code" in updates and updates["code"] and updates["code"] != coupon.code:
        existing = await _repo.get_by_code(session, updates["code"])
        if existing is not None and existing.id != coupon.id:
            raise CouponCodeExistsError()

    new_discount_type = (
        payload.discount_type.value
        if payload.discount_type is not None
        else coupon.discount_type
    )
    new_discount_value = (
        payload.discount_value if payload.discount_value is not None else coupon.discount_value
    )
    new_applies_to = (
        payload.applies_to.value if payload.applies_to is not None else coupon.applies_to
    )
    new_cat_ids = (
        list(payload.category_ids) if payload.category_ids is not None else coupon.category_ids
    )
    new_prod_ids = (
        list(payload.product_ids) if payload.product_ids is not None else coupon.product_ids
    )
    new_starts_at = payload.starts_at if payload.starts_at is not None else coupon.starts_at
    new_expires_at = payload.expires_at if payload.expires_at is not None else coupon.expires_at

    _validate_coupon_rules(
        discount_type=new_discount_type,
        discount_value=new_discount_value,
        applies_to=new_applies_to,
        category_ids=new_cat_ids,
        product_ids=new_prod_ids,
        starts_at=new_starts_at,
        expires_at=new_expires_at,
    )

    for field_name, value in updates.items():
        if field_name in ("discount_type", "applies_to") and value is not None:
            setattr(coupon, field_name, value.value if hasattr(value, "value") else value)
        else:
            setattr(coupon, field_name, value)

    saved = await _repo.update(session, coupon)
    await session.commit()
    await session.refresh(saved)
    return CouponRead.model_validate(saved)


async def delete_coupon(session: AsyncSession, coupon_id: uuid.UUID) -> None:
    coupon = await _repo.get_by_id(session, coupon_id)
    if coupon is None:
        raise CouponNotFoundError()
    await _repo.delete(session, coupon)
    await session.commit()


async def list_coupon_usages(
    session: AsyncSession,
    coupon_id: uuid.UUID,
    *,
    page: int = 1,
    page_size: int = 20,
) -> Page[CouponUsageRead]:
    if await _repo.get_by_id(session, coupon_id) is None:
        raise CouponNotFoundError()
    offset = (page - 1) * page_size
    rows, total = await _repo.list_usages(session, coupon_id, offset=offset, limit=page_size)
    items = [CouponUsageRead.model_validate(row) for row in rows]
    return Page.create(items=items, total=total, page=page, page_size=page_size)
