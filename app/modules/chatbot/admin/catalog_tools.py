"""RBAC-guarded catalog, inventory, coupon, and review tools for the admin AI copilot."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlmodel import col, select

from app.modules.audit.service import record_audit
from app.modules.catalog.models import Category, Product, ProductVariant
from app.modules.chatbot.admin.tools import AdminToolContext
from app.modules.coupons.enums import CouponAppliesTo, CouponDiscountType
from app.modules.coupons.models import Coupon
from app.modules.reviews.models import ProductReview
from app.modules.reviews.service import compute_rating_stats
from app.shared.base_model import utc_now
from app.shared.enums import ProductStatus, ReviewStatus
from app.shared.money import format_bdt
from app.shared.slug import slugify

_AdminToolHandler = Callable[[AdminToolContext, Any], Awaitable[dict[str, Any]]]

_AUDIT_VIA = "admin_ai_copilot"
_VALID_PRODUCT_STATUSES = frozenset(s.value for s in ProductStatus)
_VALID_MODERATION_STATUSES = frozenset(
    {ReviewStatus.APPROVED.value, ReviewStatus.REJECTED.value}
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _try_parse_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value.strip())
    except ValueError:
        return None


def _taka_to_poisha_int(val: float) -> int:
    return round(val * 100)


async def _find_category(ctx: AdminToolContext, slug_or_id: str) -> Category | None:
    key = slug_or_id.strip()
    parsed_id = _try_parse_uuid(key)
    if parsed_id is not None:
        return await ctx.session.get(Category, parsed_id)
    stmt = select(Category).where(col(Category.slug) == key)
    return (await ctx.session.execute(stmt)).scalar_one_or_none()


async def _find_product(ctx: AdminToolContext, slug_or_id: str) -> Product | None:
    key = slug_or_id.strip()
    parsed_id = _try_parse_uuid(key)
    if parsed_id is not None:
        stmt = select(Product).where(
            col(Product.id) == parsed_id,
            col(Product.deleted_at).is_(None),
        )
    else:
        stmt = select(Product).where(
            col(Product.slug) == key,
            col(Product.deleted_at).is_(None),
        )
    return (await ctx.session.execute(stmt)).scalar_one_or_none()


async def _find_coupon_by_code(ctx: AdminToolContext, code: str) -> Coupon | None:
    normalized = code.strip().upper()
    stmt = select(Coupon).where(col(Coupon.code) == normalized)
    return (await ctx.session.execute(stmt)).scalar_one_or_none()


async def _recompute_product_rating(
    ctx: AdminToolContext, product_id: uuid.UUID
) -> tuple[float, int]:
    stmt = (
        select(col(ProductReview.rating), func.count())
        .where(
            col(ProductReview.product_id) == product_id,
            col(ProductReview.status) == ReviewStatus.APPROVED.value,
        )
        .group_by(col(ProductReview.rating))
    )
    rows = (await ctx.session.execute(stmt)).all()
    breakdown = {int(rating): int(count) for rating, count in rows}
    avg, total = compute_rating_stats(breakdown)
    product = await ctx.session.get(Product, product_id)
    if product is not None:
        product.rating_avg = avg
        product.rating_count = total
        product.updated_at = utc_now()
        ctx.session.add(product)
    return avg, total


def _serialize_category(category: Category) -> dict[str, Any]:
    return {
        "id": str(category.id),
        "name": category.name,
        "name_bn": category.name_bn,
        "slug": category.slug,
        "description": category.description,
        "is_active": category.is_active,
    }


def _serialize_product(product: Product) -> dict[str, Any]:
    return {
        "id": str(product.id),
        "name": product.name,
        "name_bn": product.name_bn,
        "slug": product.slug,
        "status": product.status,
        "is_featured": product.is_featured,
        "base_price_poisha": product.base_price,
        "base_price_display": format_bdt(product.base_price),
        "cost_price_poisha": product.cost_price,
        "cost_price_display": (
            format_bdt(product.cost_price) if product.cost_price is not None else None
        ),
    }


def _serialize_coupon(coupon: Coupon) -> dict[str, Any]:
    return {
        "id": str(coupon.id),
        "code": coupon.code,
        "title": coupon.title,
        "discount_type": coupon.discount_type,
        "discount_value": coupon.discount_value,
        "min_order_amount_poisha": coupon.min_order_amount,
        "min_order_display": format_bdt(coupon.min_order_amount),
        "usage_count": coupon.usage_count,
        "is_active": coupon.is_active,
        "starts_at": coupon.starts_at.isoformat(),
        "expires_at": coupon.expires_at.isoformat(),
    }


# ---------------------------------------------------------------------------
# Argument schemas
# ---------------------------------------------------------------------------


class ListCategoriesArgs(BaseModel):
    limit: int = Field(default=30, ge=1, le=100)


class CreateCategoryArgs(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    name_bn: str = Field(min_length=1, max_length=150)
    slug: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool = True


class UpdateCategoryArgs(BaseModel):
    slug_or_id: str = Field(min_length=1, max_length=160)
    name: str | None = Field(default=None, min_length=1, max_length=150)
    name_bn: str | None = Field(default=None, min_length=1, max_length=150)
    is_active: bool | None = None


class ListProductsArgs(BaseModel):
    query: str | None = Field(default=None, max_length=120)
    limit: int = Field(default=15, ge=1, le=50)


class UpdateProductArgs(BaseModel):
    slug_or_id: str = Field(min_length=1, max_length=220)
    base_price_taka: float | None = Field(default=None, ge=0)
    cost_price_taka: float | None = Field(default=None, ge=0)
    status: str | None = Field(default=None, max_length=20)
    is_featured: bool | None = None


class DeleteProductArgs(BaseModel):
    slug_or_id: str = Field(min_length=1, max_length=220)
    confirm: bool = False


class UpdateVariantStockArgs(BaseModel):
    sku: str = Field(min_length=1, max_length=80)
    stock_quantity: int = Field(ge=0)
    cost_price_taka: float | None = Field(default=None, ge=0)


class ListCouponsArgs(BaseModel):
    limit: int = Field(default=20, ge=1, le=50)


class CreateCouponArgs(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    name: str = Field(min_length=1, max_length=150)
    discount_type: str = Field(default="percent", max_length=24)
    discount_value: int = Field(ge=0)
    min_order_taka: float = Field(default=0, ge=0)
    is_active: bool = True


class ToggleCouponArgs(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    is_active: bool


class DeleteCouponArgs(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    confirm: bool = False


class ListPendingReviewsArgs(BaseModel):
    limit: int = Field(default=15, ge=1, le=50)


class ModerateReviewArgs(BaseModel):
    review_id: str = Field(min_length=1, max_length=64)
    status: str = Field(min_length=1, max_length=20)


# ---------------------------------------------------------------------------
# Tool handlers
# ---------------------------------------------------------------------------


async def _tool_list_categories(
    ctx: AdminToolContext,
    args: ListCategoriesArgs,
) -> dict[str, Any]:
    stmt = (
        select(Category)
        .order_by(col(Category.sort_order).asc(), col(Category.name).asc())
        .limit(args.limit)
    )
    rows = (await ctx.session.execute(stmt)).scalars().all()
    return {"categories": [_serialize_category(c) for c in rows]}


async def _tool_create_category(
    ctx: AdminToolContext,
    args: CreateCategoryArgs,
) -> dict[str, Any]:
    slug = slugify(args.slug or args.name, max_length=160)
    if not slug:
        slug = f"cat-{uuid.uuid4().hex[:8]}"

    existing = (
        await ctx.session.execute(select(Category).where(col(Category.slug) == slug))
    ).scalar_one_or_none()
    if existing is not None:
        return {
            "error": "SLUG_EXISTS",
            "message": f"Category with slug '{slug}' already exists.",
        }

    category = Category(
        name=args.name.strip(),
        name_bn=args.name_bn.strip(),
        slug=slug,
        description=args.description.strip() if args.description else None,
        is_active=args.is_active,
    )
    ctx.session.add(category)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        ctx.user.id,
        "category.create",
        "category",
        category.id,
        before=None,
        after={**_serialize_category(category), "via": _AUDIT_VIA},
    )
    await ctx.session.commit()
    return {"category": _serialize_category(category)}


async def _tool_update_category(
    ctx: AdminToolContext,
    args: UpdateCategoryArgs,
) -> dict[str, Any]:
    category = await _find_category(ctx, args.slug_or_id)
    if category is None:
        return {
            "error": "CATEGORY_NOT_FOUND",
            "message": f"Category '{args.slug_or_id}' not found.",
        }

    before = _serialize_category(category)
    if args.name is not None:
        category.name = args.name.strip()
    if args.name_bn is not None:
        category.name_bn = args.name_bn.strip()
    if args.is_active is not None:
        category.is_active = args.is_active
    category.updated_at = utc_now()

    ctx.session.add(category)
    await ctx.session.flush()
    after = _serialize_category(category)
    await record_audit(
        ctx.session,
        ctx.user.id,
        "category.update",
        "category",
        category.id,
        before=before,
        after={**after, "via": _AUDIT_VIA},
    )
    await ctx.session.commit()
    return {"category": after}


async def _tool_list_products(
    ctx: AdminToolContext,
    args: ListProductsArgs,
) -> dict[str, Any]:
    stmt = (
        select(Product)
        .where(col(Product.deleted_at).is_(None))
        .order_by(col(Product.created_at).desc())
    )
    if args.query and args.query.strip():
        pattern = f"%{args.query.strip()}%"
        stmt = stmt.where(
            or_(
                col(Product.name).ilike(pattern),
                col(Product.name_bn).ilike(pattern),
                col(Product.slug).ilike(pattern),
            )
        )
    rows = (await ctx.session.execute(stmt.limit(args.limit))).scalars().all()
    return {"products": [_serialize_product(p) for p in rows]}


async def _tool_update_product(
    ctx: AdminToolContext,
    args: UpdateProductArgs,
) -> dict[str, Any]:
    product = await _find_product(ctx, args.slug_or_id)
    if product is None:
        return {
            "error": "PRODUCT_NOT_FOUND",
            "message": f"Product '{args.slug_or_id}' not found.",
        }

    normalized_status: str | None = None
    if args.status is not None:
        normalized_status = args.status.strip().lower()
        if normalized_status not in _VALID_PRODUCT_STATUSES:
            return {
                "error": "INVALID_STATUS",
                "message": f"Status must be one of: {', '.join(sorted(_VALID_PRODUCT_STATUSES))}.",
            }

    before = _serialize_product(product)
    if args.base_price_taka is not None:
        product.base_price = _taka_to_poisha_int(args.base_price_taka)
    if args.cost_price_taka is not None:
        product.cost_price = _taka_to_poisha_int(args.cost_price_taka)
    if normalized_status is not None:
        product.status = normalized_status
        if normalized_status == ProductStatus.ACTIVE.value and product.published_at is None:
            product.published_at = utc_now()
    if args.is_featured is not None:
        product.is_featured = args.is_featured
    product.updated_at = utc_now()

    ctx.session.add(product)
    await ctx.session.flush()
    after = _serialize_product(product)
    await record_audit(
        ctx.session,
        ctx.user.id,
        "product.update",
        "product",
        product.id,
        before=before,
        after={**after, "via": _AUDIT_VIA},
    )
    await ctx.session.commit()
    return {"product": after}


async def _tool_delete_product(
    ctx: AdminToolContext,
    args: DeleteProductArgs,
) -> dict[str, Any]:
    product = await _find_product(ctx, args.slug_or_id)
    if product is None:
        return {
            "error": "PRODUCT_NOT_FOUND",
            "message": f"Product '{args.slug_or_id}' not found.",
        }

    if not args.confirm:
        return {
            "needs_confirmation": True,
            "action": "delete_product",
            "product_id": str(product.id),
            "name": product.name,
            "slug": product.slug,
            "message": (
                f"Please confirm soft-deleting product '{product.name}' ({product.slug}) "
                "by calling delete_product again with confirm=True."
            ),
        }

    before = _serialize_product(product)
    now = utc_now()
    product.deleted_at = now
    product.updated_at = now
    ctx.session.add(product)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        ctx.user.id,
        "product.delete",
        "product",
        product.id,
        before=before,
        after={
            "deleted_at": now.isoformat(),
            "slug": product.slug,
            "via": _AUDIT_VIA,
        },
    )
    await ctx.session.commit()
    return {
        "deleted": True,
        "product_id": str(product.id),
        "name": product.name,
        "slug": product.slug,
    }


async def _tool_update_variant_stock(
    ctx: AdminToolContext,
    args: UpdateVariantStockArgs,
) -> dict[str, Any]:
    sku_key = args.sku.strip().lower()
    stmt = select(ProductVariant).where(func.lower(ProductVariant.sku) == sku_key)
    variant = (await ctx.session.execute(stmt)).scalar_one_or_none()
    if variant is None:
        return {
            "error": "VARIANT_NOT_FOUND",
            "message": f"Variant with SKU '{args.sku}' not found.",
        }

    before = {
        "sku": variant.sku,
        "stock_quantity": variant.stock_quantity,
        "cost_price_poisha": variant.cost_price,
    }
    variant.stock_quantity = args.stock_quantity
    if args.cost_price_taka is not None:
        variant.cost_price = _taka_to_poisha_int(args.cost_price_taka)
    variant.updated_at = utc_now()

    ctx.session.add(variant)
    await ctx.session.flush()
    after = {
        "variant_id": str(variant.id),
        "sku": variant.sku,
        "title": variant.title,
        "stock_quantity": variant.stock_quantity,
        "reserved_quantity": variant.reserved_quantity,
        "available": variant.stock_quantity - variant.reserved_quantity,
        "cost_price_poisha": variant.cost_price,
        "cost_price_display": (
            format_bdt(variant.cost_price) if variant.cost_price is not None else None
        ),
    }
    await record_audit(
        ctx.session,
        ctx.user.id,
        "inventory.update",
        "product_variant",
        variant.id,
        before=before,
        after={**after, "via": _AUDIT_VIA},
    )
    await ctx.session.commit()
    return {"variant": after}


async def _tool_list_coupons(
    ctx: AdminToolContext,
    args: ListCouponsArgs,
) -> dict[str, Any]:
    stmt = select(Coupon).order_by(col(Coupon.created_at).desc()).limit(args.limit)
    rows = (await ctx.session.execute(stmt)).scalars().all()
    return {"coupons": [_serialize_coupon(c) for c in rows]}


async def _tool_create_coupon(
    ctx: AdminToolContext,
    args: CreateCouponArgs,
) -> dict[str, Any]:
    code = args.code.strip().upper()
    existing = await _find_coupon_by_code(ctx, code)
    if existing is not None:
        return {
            "error": "COUPON_CODE_EXISTS",
            "message": f"Coupon code '{code}' already exists.",
        }

    raw_type = args.discount_type.strip().lower()
    if raw_type == "percent":
        discount_type = CouponDiscountType.PERCENTAGE.value
    elif raw_type in {
        CouponDiscountType.PERCENTAGE.value,
        CouponDiscountType.FIXED.value,
        CouponDiscountType.FREE_DELIVERY.value,
    }:
        discount_type = raw_type
    else:
        return {
            "error": "INVALID_DISCOUNT_TYPE",
            "message": "discount_type must be one of: percent, percentage, fixed, free_delivery.",
        }

    if discount_type == CouponDiscountType.PERCENTAGE.value and not (
        1 <= args.discount_value <= 100
    ):
        return {
            "error": "INVALID_DISCOUNT_VALUE",
            "message": "Percentage discount_value must be between 1 and 100.",
        }
    if discount_type == CouponDiscountType.FIXED.value and args.discount_value <= 0:
        return {
            "error": "INVALID_DISCOUNT_VALUE",
            "message": "Fixed discount_value (in poisha) must be greater than 0.",
        }
    if discount_type == CouponDiscountType.FREE_DELIVERY.value and args.discount_value != 0:
        return {
            "error": "INVALID_DISCOUNT_VALUE",
            "message": "free_delivery discount_value must be 0.",
        }

    now = utc_now()
    title = args.name.strip()
    coupon = Coupon(
        code=code,
        title=title,
        title_bn=title,
        discount_type=discount_type,
        discount_value=args.discount_value,
        min_order_amount=_taka_to_poisha_int(args.min_order_taka),
        applies_to=CouponAppliesTo.ALL.value,
        starts_at=now,
        expires_at=now + timedelta(days=365),
        is_active=args.is_active,
        created_by=ctx.user.id,
    )
    ctx.session.add(coupon)
    await ctx.session.flush()
    after = _serialize_coupon(coupon)
    await record_audit(
        ctx.session,
        ctx.user.id,
        "coupon.create",
        "coupon",
        coupon.id,
        before=None,
        after={**after, "via": _AUDIT_VIA},
    )
    await ctx.session.commit()
    return {"coupon": after}


async def _tool_toggle_coupon(
    ctx: AdminToolContext,
    args: ToggleCouponArgs,
) -> dict[str, Any]:
    coupon = await _find_coupon_by_code(ctx, args.code)
    if coupon is None:
        return {
            "error": "COUPON_NOT_FOUND",
            "message": f"Coupon '{args.code.strip().upper()}' not found.",
        }

    before = {"code": coupon.code, "is_active": coupon.is_active}
    coupon.is_active = args.is_active
    coupon.updated_at = utc_now()
    ctx.session.add(coupon)
    await ctx.session.flush()
    after = _serialize_coupon(coupon)
    await record_audit(
        ctx.session,
        ctx.user.id,
        "coupon.update",
        "coupon",
        coupon.id,
        before=before,
        after={**after, "via": _AUDIT_VIA},
    )
    await ctx.session.commit()
    return {"coupon": after}


async def _tool_delete_coupon(
    ctx: AdminToolContext,
    args: DeleteCouponArgs,
) -> dict[str, Any]:
    coupon = await _find_coupon_by_code(ctx, args.code)
    if coupon is None:
        return {
            "error": "COUPON_NOT_FOUND",
            "message": f"Coupon '{args.code.strip().upper()}' not found.",
        }

    if not args.confirm:
        return {
            "needs_confirmation": True,
            "action": "delete_coupon",
            "coupon_id": str(coupon.id),
            "code": coupon.code,
            "title": coupon.title,
            "message": (
                f"Please confirm deleting coupon '{coupon.code}' "
                "by calling delete_coupon again with confirm=True."
            ),
        }

    before = _serialize_coupon(coupon)
    coupon_id = coupon.id
    code = coupon.code
    await ctx.session.delete(coupon)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        ctx.user.id,
        "coupon.delete",
        "coupon",
        coupon_id,
        before=before,
        after={"deleted": True, "code": code, "via": _AUDIT_VIA},
    )
    await ctx.session.commit()
    return {"deleted": True, "coupon_id": str(coupon_id), "code": code}


async def _tool_list_pending_reviews(
    ctx: AdminToolContext,
    args: ListPendingReviewsArgs,
) -> dict[str, Any]:
    stmt = (
        select(ProductReview)
        .where(col(ProductReview.status) == ReviewStatus.PENDING.value)
        .order_by(col(ProductReview.created_at).asc())
        .limit(args.limit)
    )
    rows = (await ctx.session.execute(stmt)).scalars().all()
    return {
        "reviews": [
            {
                "id": str(r.id),
                "product_id": str(r.product_id),
                "rating": r.rating,
                "title": r.title,
                "comment": r.comment,
                "is_verified_purchase": r.is_verified_purchase,
                "status": r.status,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


async def _tool_moderate_review(
    ctx: AdminToolContext,
    args: ModerateReviewArgs,
) -> dict[str, Any]:
    review_uuid = _try_parse_uuid(args.review_id)
    if review_uuid is None:
        return {
            "error": "INVALID_REVIEW_ID",
            "message": f"Invalid review_id '{args.review_id}'.",
        }

    new_status = args.status.strip().lower()
    if new_status not in _VALID_MODERATION_STATUSES:
        return {
            "error": "INVALID_STATUS",
            "message": "status must be 'approved' or 'rejected'.",
        }

    review = await ctx.session.get(ProductReview, review_uuid)
    if review is None:
        return {
            "error": "REVIEW_NOT_FOUND",
            "message": f"Review '{args.review_id}' not found.",
        }

    before = {"id": str(review.id), "status": review.status, "rating": review.rating}
    review.status = new_status
    review.updated_at = utc_now()
    ctx.session.add(review)
    await ctx.session.flush()
    rating_avg, rating_count = await _recompute_product_rating(ctx, review.product_id)

    after = {
        "id": str(review.id),
        "product_id": str(review.product_id),
        "status": review.status,
        "rating": review.rating,
        "product_rating_avg": rating_avg,
        "product_rating_count": rating_count,
    }
    await record_audit(
        ctx.session,
        ctx.user.id,
        "review.moderate",
        "product_review",
        review.id,
        before=before,
        after={**after, "via": _AUDIT_VIA},
    )
    await ctx.session.commit()
    return {"review": after}


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------

CATALOG_TOOL_PERMISSIONS: dict[str, str] = {
    "list_categories": "category:read",
    "create_category": "category:create",
    "update_category": "category:update",
    "list_products": "product:read",
    "update_product": "product:update",
    "delete_product": "product:delete",
    "update_variant_stock": "inventory:update",
    "list_coupons": "coupon:read",
    "create_coupon": "coupon:create",
    "toggle_coupon": "coupon:update",
    "delete_coupon": "coupon:delete",
    "list_pending_reviews": "review:moderate",
    "moderate_review": "review:moderate",
}

CATALOG_TOOLS: dict[str, tuple[type[BaseModel], _AdminToolHandler]] = {
    "list_categories": (ListCategoriesArgs, _tool_list_categories),
    "create_category": (CreateCategoryArgs, _tool_create_category),
    "update_category": (UpdateCategoryArgs, _tool_update_category),
    "list_products": (ListProductsArgs, _tool_list_products),
    "update_product": (UpdateProductArgs, _tool_update_product),
    "delete_product": (DeleteProductArgs, _tool_delete_product),
    "update_variant_stock": (UpdateVariantStockArgs, _tool_update_variant_stock),
    "list_coupons": (ListCouponsArgs, _tool_list_coupons),
    "create_coupon": (CreateCouponArgs, _tool_create_coupon),
    "toggle_coupon": (ToggleCouponArgs, _tool_toggle_coupon),
    "delete_coupon": (DeleteCouponArgs, _tool_delete_coupon),
    "list_pending_reviews": (ListPendingReviewsArgs, _tool_list_pending_reviews),
    "moderate_review": (ModerateReviewArgs, _tool_moderate_review),
}

__all__ = ["CATALOG_TOOLS", "CATALOG_TOOL_PERMISSIONS"]
