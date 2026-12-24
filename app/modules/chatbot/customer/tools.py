"""Strictly typed read-only customer chatbot tools (plan §24 layer 3)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import sqlalchemy as sa
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.chatbot.rag.retriever import HybridRetriever
from app.modules.coupons.service import validate_and_calculate
from app.modules.settings.service import get_bkash_config
from app.shared.money import format_bdt
from app.shared.phone import mask_phone, normalize_bd_phone

MAX_TOOL_CALLS = 4
TOOL_TIMEOUT_SECONDS = 5.0

# Standalone read-only Core table references (zero raw SQL, zero writes, no circular imports).
_products_tbl = sa.table(
    "products",
    sa.column("id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("name_bn", sa.String()),
    sa.column("slug", sa.String()),
    sa.column("base_price", sa.Integer()),
    sa.column("material", sa.String()),
    sa.column("material_bn", sa.String()),
    sa.column("short_description", sa.String()),
    sa.column("short_description_bn", sa.String()),
    sa.column("status", sa.String()),
    sa.column("rating_avg", sa.Float()),
    sa.column("rating_count", sa.Integer()),
    sa.column("deleted_at", sa.DateTime(timezone=True)),
)
_variants_tbl = sa.table(
    "product_variants",
    sa.column("id", sa.Uuid()),
    sa.column("product_id", sa.Uuid()),
    sa.column("sku", sa.String()),
    sa.column("title", sa.String()),
    sa.column("price", sa.Integer()),
    sa.column("stock_quantity", sa.Integer()),
    sa.column("reserved_quantity", sa.Integer()),
    sa.column("allow_backorder", sa.Boolean()),
    sa.column("is_active", sa.Boolean()),
)
_shipping_zones_tbl = sa.table(
    "shipping_zones",
    sa.column("id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("name_bn", sa.String()),
    sa.column("districts", sa.JSON()),
    sa.column("charge", sa.Integer()),
    sa.column("estimated_days", sa.String()),
    sa.column("estimated_days_bn", sa.String()),
    sa.column("is_active", sa.Boolean()),
)
_orders_tbl = sa.table(
    "orders",
    sa.column("id", sa.Uuid()),
    sa.column("order_number", sa.String()),
    sa.column("user_id", sa.Uuid()),
    sa.column("customer_phone", sa.String()),
    sa.column("status", sa.String()),
    sa.column("payment_status", sa.String()),
    sa.column("total", sa.Integer()),
    sa.column("advance_required", sa.Integer()),
    sa.column("advance_paid", sa.Integer()),
    sa.column("cod_due", sa.Integer()),
    sa.column("created_at", sa.DateTime(timezone=True)),
)


# ---------------------------------------------------------------------------
# Strict Pydantic input schemas for all 10 customer tools
# ---------------------------------------------------------------------------


class SearchProductsArgs(BaseModel):
    query: str = Field(min_length=1, max_length=120)
    limit: int = Field(default=5, ge=1, le=10)


class ProductDetailsArgs(BaseModel):
    slug: str = Field(min_length=1, max_length=220)


class VariantStockArgs(BaseModel):
    variant_id: uuid.UUID


class DeliveryChargeArgs(BaseModel):
    district: str = Field(min_length=1, max_length=100)


class EmptyArgs(BaseModel):
    pass


class ValidateCouponArgs(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    subtotal_poisha: int = Field(ge=0)
    delivery_charge_poisha: int = Field(default=0, ge=0)


class TrackOrderArgs(BaseModel):
    order_number: str = Field(min_length=3, max_length=40)
    phone: str = Field(min_length=6, max_length=25)


class SearchKnowledgeArgs(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    top_k: int = Field(default=4, ge=1, le=8)


class HandoffSupportArgs(BaseModel):
    reason: str = Field(min_length=1, max_length=300)


@dataclass
class CustomerToolContext:
    session: AsyncSession
    user_id: uuid.UUID | None = None
    calls_used: int = 0
    max_calls: int = MAX_TOOL_CALLS
    cards_products: list[dict[str, Any]] = field(default_factory=list)
    allowed_bkash_numbers: set[str] = field(default_factory=set)
    allowed_taka_amounts: set[int] = field(default_factory=set)
    allowed_phones: set[str] = field(default_factory=set)
    action: str | None = None
    tracked_order: dict[str, Any] | None = None


async def _tool_search_products(
    ctx: CustomerToolContext,
    args: SearchProductsArgs,
) -> dict[str, Any]:
    pattern = f"%{args.query.strip()}%"
    stmt = (
        select(
            _products_tbl.c.id,
            _products_tbl.c.name,
            _products_tbl.c.name_bn,
            _products_tbl.c.slug,
            _products_tbl.c.base_price,
            _products_tbl.c.rating_avg,
        )
        .where(
            _products_tbl.c.deleted_at.is_(None),
            _products_tbl.c.status == "active",
            or_(
                _products_tbl.c.name.ilike(pattern),
                _products_tbl.c.name_bn.ilike(pattern),
                _products_tbl.c.short_description.ilike(pattern),
                _products_tbl.c.short_description_bn.ilike(pattern),
            ),
        )
        .limit(args.limit)
    )
    rows = (await ctx.session.execute(stmt)).mappings().all()
    products: list[dict[str, Any]] = []
    for row in rows:
        price_poisha = int(row["base_price"])
        ctx.allowed_taka_amounts.add(price_poisha // 100)
        card = {
            "product_id": str(row["id"]),
            "name": row["name"],
            "name_bn": row["name_bn"],
            "slug": row["slug"],
            "price": price_poisha,
            "price_display": format_bdt(price_poisha),
            "rating_avg": float(row["rating_avg"] or 0.0),
        }
        products.append(card)
        ctx.cards_products.append(card)
    return {"products": products, "count": len(products)}


async def _tool_get_product_details(
    ctx: CustomerToolContext,
    args: ProductDetailsArgs,
) -> dict[str, Any]:
    stmt = select(
        _products_tbl.c.id,
        _products_tbl.c.name,
        _products_tbl.c.name_bn,
        _products_tbl.c.slug,
        _products_tbl.c.base_price,
        _products_tbl.c.material,
        _products_tbl.c.material_bn,
        _products_tbl.c.short_description,
        _products_tbl.c.short_description_bn,
    ).where(
        _products_tbl.c.slug == args.slug.strip(),
        _products_tbl.c.deleted_at.is_(None),
        _products_tbl.c.status == "active",
    )
    prod = (await ctx.session.execute(stmt)).mappings().one_or_none()
    if prod is None:
        return {"found": False, "message": "পণ্যটি পাওয়া যায়নি।"}

    var_stmt = select(
        _variants_tbl.c.id,
        _variants_tbl.c.title,
        _variants_tbl.c.price,
        _variants_tbl.c.stock_quantity,
        _variants_tbl.c.reserved_quantity,
        _variants_tbl.c.allow_backorder,
    ).where(
        _variants_tbl.c.product_id == prod["id"],
        _variants_tbl.c.is_active.is_(True),
    )
    variants = (await ctx.session.execute(var_stmt)).mappings().all()
    base_price = int(prod["base_price"])
    ctx.allowed_taka_amounts.add(base_price // 100)
    var_list = []
    for v in variants:
        eff_price = int(v["price"]) if v["price"] is not None else base_price
        ctx.allowed_taka_amounts.add(eff_price // 100)
        available = max(0, int(v["stock_quantity"]) - int(v["reserved_quantity"]))
        var_list.append(
            {
                "variant_id": str(v["id"]),
                "title": v["title"],
                "price": eff_price,
                "price_display": format_bdt(eff_price),
                "in_stock": bool(v["allow_backorder"]) or available > 0,
                "available": available,
            }
        )
    card = {
        "product_id": str(prod["id"]),
        "name": prod["name"],
        "name_bn": prod["name_bn"],
        "slug": prod["slug"],
        "price": base_price,
        "price_display": format_bdt(base_price),
        "in_stock": any(v["in_stock"] for v in var_list),
    }
    ctx.cards_products.append(card)
    return {
        "found": True,
        "product": {
            **card,
            "material": prod["material"],
            "material_bn": prod["material_bn"],
            "short_description": prod["short_description"],
            "short_description_bn": prod["short_description_bn"],
            "variants": var_list,
        },
    }


async def _tool_check_variant_stock(
    ctx: CustomerToolContext,
    args: VariantStockArgs,
) -> dict[str, Any]:
    stmt = select(
        _variants_tbl.c.id,
        _variants_tbl.c.title,
        _variants_tbl.c.stock_quantity,
        _variants_tbl.c.reserved_quantity,
        _variants_tbl.c.allow_backorder,
        _variants_tbl.c.is_active,
    ).where(_variants_tbl.c.id == args.variant_id)
    row = (await ctx.session.execute(stmt)).mappings().one_or_none()
    if row is None or not row["is_active"]:
        return {"found": False, "in_stock": False}
    available = max(0, int(row["stock_quantity"]) - int(row["reserved_quantity"]))
    return {
        "found": True,
        "variant_id": str(row["id"]),
        "title": row["title"],
        "available": available,
        "in_stock": bool(row["allow_backorder"]) or available > 0,
    }


async def _tool_get_delivery_charge(
    ctx: CustomerToolContext,
    args: DeliveryChargeArgs,
) -> dict[str, Any]:
    needle = args.district.strip().lower()
    stmt = select(
        _shipping_zones_tbl.c.name,
        _shipping_zones_tbl.c.name_bn,
        _shipping_zones_tbl.c.districts,
        _shipping_zones_tbl.c.charge,
        _shipping_zones_tbl.c.estimated_days,
        _shipping_zones_tbl.c.estimated_days_bn,
    ).where(_shipping_zones_tbl.c.is_active.is_(True))
    zones = (await ctx.session.execute(stmt)).mappings().all()

    if needle and needle not in ("all", "bangladesh", "bd", "সারাদেশ"):
        for z in zones:
            districts = [str(d).lower() for d in (z["districts"] or [])]
            if (
                needle in str(z["name"]).lower()
                or needle in str(z["name_bn"]).lower()
                or any(needle in d for d in districts)
            ):
                charge = int(z["charge"])
                ctx.allowed_taka_amounts.add(charge // 100)
                return {
                    "matched": True,
                    "zone_name": z["name"],
                    "zone_name_bn": z["name_bn"],
                    "charge": charge,
                    "charge_display": format_bdt(charge),
                    "estimated_days": z["estimated_days"],
                    "estimated_days_bn": z["estimated_days_bn"],
                    "note_bn": (
                        "নেত্রকোনা থেকে পাঠানো হয়; COD তে ডেলিভারি চার্জ অগ্রিম বিকাশ করতে হয়।"
                    ),
                }

    # Return all active shipping zones when no specific district was matched/requested.
    all_zones: list[dict[str, Any]] = []
    for z in zones:
        charge = int(z["charge"])
        ctx.allowed_taka_amounts.add(charge // 100)
        all_zones.append(
            {
                "zone_name": z["name"],
                "zone_name_bn": z["name_bn"],
                "charge": charge,
                "charge_display": format_bdt(charge),
                "estimated_days": z["estimated_days"],
                "estimated_days_bn": z["estimated_days_bn"],
            }
        )
    if all_zones:
        return {
            "matched": True,
            "zones": all_zones,
            "note_bn": "নেত্রকোনা থেকে পাঠানো হয়; COD তে ডেলিভারি চার্জ অগ্রিম বিকাশ করতে হয়।",
        }
    return {
        "matched": False,
        "message": "এই জেলার জন্য নির্দিষ্ট ডেলিভারি চার্জ পাওয়া যায়নি। সাপোর্টে যোগাযোগ করুন।",
    }


async def _tool_get_payment_instructions(
    ctx: CustomerToolContext,
    _args: EmptyArgs,
) -> dict[str, Any]:
    cfg = await get_bkash_config(ctx.session)
    if cfg.number:
        ctx.allowed_bkash_numbers.add(cfg.number)
    return {
        "bkash_enabled": cfg.enabled,
        "bkash_number": cfg.number,
        "bkash_account_type": cfg.account_type,
        "instructions_bn": cfg.instructions_bn,
        "instructions_en": cfg.instructions_en,
        "policy_bn": "COD অর্ডারে ডেলিভারি চার্জ আগে বিকাশ পার্সোনালে Send Money করতে হবে।",
    }


async def _tool_validate_coupon(
    ctx: CustomerToolContext,
    args: ValidateCouponArgs,
) -> dict[str, Any]:
    try:
        calc = await validate_and_calculate(
            ctx.session,
            code=args.code,
            subtotal=args.subtotal_poisha,
            delivery_charge=args.delivery_charge_poisha,
            user_id=ctx.user_id,
        )
        ctx.allowed_taka_amounts.add(calc.discount_amount // 100)
        return {
            "valid": True,
            "code": calc.code,
            "discount_type": calc.discount_type,
            "discount_amount": calc.discount_amount,
            "discount_display": format_bdt(calc.discount_amount),
            "free_delivery": calc.free_delivery,
        }
    except Exception as exc:
        return {"valid": False, "code": args.code.upper(), "message": str(exc)}


async def _tool_track_order(
    ctx: CustomerToolContext,
    args: TrackOrderArgs,
) -> dict[str, Any]:
    """Require BOTH order_number AND matching normalized BD phone (IDOR protection)."""
    try:
        norm_phone = normalize_bd_phone(args.phone)
    except ValueError:
        return {"found": False, "message": "সঠিক মোবাইল নম্বর দিন।"}

    stmt = select(
        _orders_tbl.c.order_number,
        _orders_tbl.c.customer_phone,
        _orders_tbl.c.status,
        _orders_tbl.c.payment_status,
        _orders_tbl.c.total,
        _orders_tbl.c.advance_required,
        _orders_tbl.c.advance_paid,
        _orders_tbl.c.cod_due,
    ).where(
        _orders_tbl.c.order_number == args.order_number.strip().upper(),
        _orders_tbl.c.customer_phone == norm_phone,
    )
    row = (await ctx.session.execute(stmt)).mappings().one_or_none()
    if row is None:
        return {"found": False, "message": "অর্ডার নম্বর অথবা ফোন নম্বর মেলেনি।"}

    total = int(row["total"])
    cod_due = int(row["cod_due"])
    ctx.allowed_taka_amounts.update({total // 100, cod_due // 100})
    order_card = {
        "order_number": row["order_number"],
        "phone_masked": mask_phone(row["customer_phone"]),
        "status": row["status"],
        "payment_status": row["payment_status"],
        "total": total,
        "total_display": format_bdt(total),
        "cod_due": cod_due,
        "cod_due_display": format_bdt(cod_due),
    }
    ctx.tracked_order = order_card
    return {"found": True, "order": order_card}


async def _tool_get_my_orders(
    ctx: CustomerToolContext,
    _args: EmptyArgs,
) -> dict[str, Any]:
    if ctx.user_id is None:
        return {"authenticated": False, "orders": [], "message": "নিজের অর্ডার দেখতে লগইন করুন।"}

    stmt = (
        select(
            _orders_tbl.c.order_number,
            _orders_tbl.c.status,
            _orders_tbl.c.payment_status,
            _orders_tbl.c.total,
            _orders_tbl.c.created_at,
        )
        .where(_orders_tbl.c.user_id == ctx.user_id)
        .order_by(_orders_tbl.c.created_at.desc())
        .limit(5)
    )
    rows = (await ctx.session.execute(stmt)).mappings().all()
    orders = []
    for row in rows:
        total = int(row["total"])
        ctx.allowed_taka_amounts.add(total // 100)
        orders.append(
            {
                "order_number": row["order_number"],
                "status": row["status"],
                "payment_status": row["payment_status"],
                "total": total,
                "total_display": format_bdt(total),
            }
        )
    return {"authenticated": True, "orders": orders}


async def _tool_search_knowledge(
    ctx: CustomerToolContext,
    args: SearchKnowledgeArgs,
) -> dict[str, Any]:
    retriever = HybridRetriever()
    chunks = await retriever.retrieve(ctx.session, args.query, top_k=args.top_k)
    return {
        "results": [
            {"content": c.content, "source_type": c.source_type, "score": round(c.score, 4)}
            for c in chunks
        ]
    }


async def _tool_handoff_to_support(
    ctx: CustomerToolContext,
    args: HandoffSupportArgs,
) -> dict[str, Any]:
    ctx.action = "open_support"
    return {
        "action": "open_support",
        "reason": args.reason,
        "message_bn": "আপনাকে আমাদের লাইভ সাপোর্ট টিমের সাথে যুক্ত করার অনুরোধ করা হচ্ছে।",
    }


_ToolHandler = Callable[[CustomerToolContext, Any], Awaitable[dict[str, Any]]]

CUSTOMER_TOOLS: dict[str, tuple[type[BaseModel], _ToolHandler]] = {
    "search_products": (SearchProductsArgs, _tool_search_products),
    "get_product_details": (ProductDetailsArgs, _tool_get_product_details),
    "check_variant_stock": (VariantStockArgs, _tool_check_variant_stock),
    "get_delivery_charge": (DeliveryChargeArgs, _tool_get_delivery_charge),
    "get_payment_instructions": (EmptyArgs, _tool_get_payment_instructions),
    "validate_coupon": (ValidateCouponArgs, _tool_validate_coupon),
    "track_order": (TrackOrderArgs, _tool_track_order),
    "get_my_orders": (EmptyArgs, _tool_get_my_orders),
    "search_knowledge": (SearchKnowledgeArgs, _tool_search_knowledge),
    "handoff_to_support": (HandoffSupportArgs, _tool_handoff_to_support),
}


async def dispatch_customer_tool(
    ctx: CustomerToolContext,
    tool_name: str,
    raw_args: dict[str, Any] | None = None,
    *,
    timeout_seconds: float = TOOL_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Validate Pydantic args, enforce max calls & timeout, and execute read-only tool."""
    if ctx.calls_used >= ctx.max_calls:
        return {"ok": False, "error": "TOOL_CALL_LIMIT_EXCEEDED"}

    spec = CUSTOMER_TOOLS.get(tool_name)
    if spec is None:
        return {"ok": False, "error": "UNKNOWN_TOOL"}

    schema_cls, handler = spec
    try:
        parsed = schema_cls.model_validate(raw_args or {})
    except ValidationError as exc:
        return {"ok": False, "error": "INVALID_TOOL_ARGS", "details": exc.errors()}

    ctx.calls_used += 1
    try:
        data = await asyncio.wait_for(handler(ctx, parsed), timeout=timeout_seconds)
        return {"ok": True, "tool": tool_name, "data": data}
    except TimeoutError:
        return {"ok": False, "tool": tool_name, "error": "TOOL_TIMEOUT"}
