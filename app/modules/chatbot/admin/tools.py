"""RBAC-enforced, strictly read-only admin chatbot tools (ZERO raw SQL)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import sqlalchemy as sa
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import CurrentUser
from app.modules.chatbot.exceptions import ToolPermissionDeniedError
from app.modules.chatbot.guardrails.rbac_guard import enforce_tool_permission
from app.shared.money import format_bdt

MAX_TOOL_CALLS = 6
TOOL_TIMEOUT_SECONDS = 5.0

# Standalone read-only Core table references (never raw SQL).
_orders_tbl = sa.table(
    "orders",
    sa.column("id", sa.Uuid()),
    sa.column("order_number", sa.String()),
    sa.column("customer_name", sa.String()),
    sa.column("customer_phone", sa.String()),
    sa.column("status", sa.String()),
    sa.column("payment_status", sa.String()),
    sa.column("total", sa.Integer()),
    sa.column("advance_paid", sa.Integer()),
    sa.column("cod_due", sa.Integer()),
    sa.column("created_at", sa.DateTime(timezone=True)),
)
_order_items_tbl = sa.table(
    "order_items",
    sa.column("order_id", sa.Uuid()),
    sa.column("product_name", sa.String()),
    sa.column("product_name_bn", sa.String()),
    sa.column("quantity", sa.Integer()),
    sa.column("line_total", sa.Integer()),
)
_payments_tbl = sa.table(
    "payments",
    sa.column("id", sa.Uuid()),
    sa.column("order_id", sa.Uuid()),
    sa.column("amount", sa.Integer()),
    sa.column("status", sa.String()),
    sa.column("bkash_sender_number", sa.String()),
    sa.column("bkash_trx_id", sa.String()),
    sa.column("created_at", sa.DateTime(timezone=True)),
)
_variants_tbl = sa.table(
    "product_variants",
    sa.column("id", sa.Uuid()),
    sa.column("sku", sa.String()),
    sa.column("title", sa.String()),
    sa.column("stock_quantity", sa.Integer()),
    sa.column("reserved_quantity", sa.Integer()),
    sa.column("low_stock_threshold", sa.Integer()),
    sa.column("is_active", sa.Boolean()),
)
_support_threads_tbl = sa.table(
    "support_threads",
    sa.column("id", sa.Uuid()),
    sa.column("customer_name", sa.String()),
    sa.column("subject", sa.String()),
    sa.column("status", sa.String()),
    sa.column("unread_by_admin", sa.Integer()),
    sa.column("last_message_at", sa.DateTime(timezone=True)),
)
_users_tbl = sa.table(
    "users",
    sa.column("id", sa.Uuid()),
    sa.column("email", sa.String()),
    sa.column("full_name", sa.String()),
    sa.column("phone", sa.String()),
    sa.column("status", sa.String()),
)


class EmptyArgs(BaseModel):
    pass


class ListOrdersArgs(BaseModel):
    status: str | None = Field(default=None, max_length=32)
    limit: int = Field(default=10, ge=1, le=25)


class LimitArgs(BaseModel):
    limit: int = Field(default=10, ge=1, le=25)


class CustomerLookupArgs(BaseModel):
    query: str = Field(min_length=2, max_length=120)
    limit: int = Field(default=5, ge=1, le=10)


@dataclass
class AdminToolContext:
    session: AsyncSession
    user: CurrentUser
    calls_used: int = 0
    max_calls: int = MAX_TOOL_CALLS
    guardrail_flags: list[str] = field(default_factory=list)


async def _tool_sales_summary(
    ctx: AdminToolContext,
    _args: EmptyArgs,
) -> dict[str, Any]:
    stmt = select(
        func.count().label("order_count"),
        func.coalesce(func.sum(_orders_tbl.c.total), 0).label("gross_total"),
        func.coalesce(func.sum(_orders_tbl.c.advance_paid), 0).label("advance_collected"),
        func.coalesce(func.sum(_orders_tbl.c.cod_due), 0).label("cod_pending"),
    ).where(_orders_tbl.c.status != "cancelled")
    row = (await ctx.session.execute(stmt)).mappings().one()
    gross = int(row["gross_total"] or 0)
    adv = int(row["advance_collected"] or 0)
    cod = int(row["cod_pending"] or 0)
    return {
        "order_count": int(row["order_count"] or 0),
        "gross_total_poisha": gross,
        "gross_total_display": format_bdt(gross),
        "advance_collected_poisha": adv,
        "advance_collected_display": format_bdt(adv),
        "cod_pending_poisha": cod,
        "cod_pending_display": format_bdt(cod),
    }


async def _tool_list_orders(
    ctx: AdminToolContext,
    args: ListOrdersArgs,
) -> dict[str, Any]:
    stmt = select(
        _orders_tbl.c.order_number,
        _orders_tbl.c.customer_name,
        _orders_tbl.c.status,
        _orders_tbl.c.payment_status,
        _orders_tbl.c.total,
    ).order_by(_orders_tbl.c.created_at.desc())
    if args.status:
        stmt = stmt.where(_orders_tbl.c.status == args.status.strip().lower())
    rows = (await ctx.session.execute(stmt.limit(args.limit))).mappings().all()
    return {
        "orders": [
            {
                "order_number": r["order_number"],
                "customer_name": r["customer_name"],
                "status": r["status"],
                "payment_status": r["payment_status"],
                "total_display": format_bdt(int(r["total"])),
            }
            for r in rows
        ]
    }


async def _tool_pending_bkash_verifications(
    ctx: AdminToolContext,
    args: LimitArgs,
) -> dict[str, Any]:
    stmt = (
        select(
            _payments_tbl.c.id,
            _payments_tbl.c.order_id,
            _payments_tbl.c.amount,
            _payments_tbl.c.bkash_sender_number,
            _payments_tbl.c.bkash_trx_id,
        )
        .where(_payments_tbl.c.status == "pending_verification")
        .order_by(_payments_tbl.c.created_at.asc())
        .limit(args.limit)
    )
    rows = (await ctx.session.execute(stmt)).mappings().all()
    return {
        "pending_count": len(rows),
        "items": [
            {
                "payment_id": str(r["id"]),
                "order_id": str(r["order_id"]),
                "amount_display": format_bdt(int(r["amount"])),
                "sender_number": r["bkash_sender_number"],
                "trx_id": r["bkash_trx_id"],
            }
            for r in rows
        ],
    }


async def _tool_low_stock_items(
    ctx: AdminToolContext,
    args: LimitArgs,
) -> dict[str, Any]:
    available_expr = _variants_tbl.c.stock_quantity - _variants_tbl.c.reserved_quantity
    stmt = (
        select(
            _variants_tbl.c.id,
            _variants_tbl.c.sku,
            _variants_tbl.c.title,
            _variants_tbl.c.stock_quantity,
            _variants_tbl.c.reserved_quantity,
            _variants_tbl.c.low_stock_threshold,
        )
        .where(
            _variants_tbl.c.is_active.is_(True),
            available_expr <= _variants_tbl.c.low_stock_threshold,
        )
        .order_by(available_expr.asc())
        .limit(args.limit)
    )
    rows = (await ctx.session.execute(stmt)).mappings().all()
    return {
        "items": [
            {
                "variant_id": str(r["id"]),
                "sku": r["sku"],
                "title": r["title"],
                "available": int(r["stock_quantity"]) - int(r["reserved_quantity"]),
                "threshold": int(r["low_stock_threshold"]),
            }
            for r in rows
        ]
    }


async def _tool_top_products(
    ctx: AdminToolContext,
    args: LimitArgs,
) -> dict[str, Any]:
    qty_sum = func.sum(_order_items_tbl.c.quantity).label("units_sold")
    rev_sum = func.sum(_order_items_tbl.c.line_total).label("revenue")
    joined = _order_items_tbl.join(
        _orders_tbl,
        _order_items_tbl.c.order_id == _orders_tbl.c.id,
    )
    stmt = (
        select(
            _order_items_tbl.c.product_name,
            _order_items_tbl.c.product_name_bn,
            qty_sum,
            rev_sum,
        )
        .select_from(joined)
        .where(~_orders_tbl.c.status.in_(["cancelled", "returned"]))
        .group_by(_order_items_tbl.c.product_name, _order_items_tbl.c.product_name_bn)
        .order_by(qty_sum.desc())
        .limit(args.limit)
    )
    rows = (await ctx.session.execute(stmt)).mappings().all()
    return {
        "products": [
            {
                "name": r["product_name"],
                "name_bn": r["product_name_bn"],
                "units_sold": int(r["units_sold"] or 0),
                "revenue_display": format_bdt(int(r["revenue"] or 0)),
            }
            for r in rows
        ]
    }


async def _tool_open_support_threads(
    ctx: AdminToolContext,
    args: LimitArgs,
) -> dict[str, Any]:
    stmt = (
        select(
            _support_threads_tbl.c.id,
            _support_threads_tbl.c.customer_name,
            _support_threads_tbl.c.subject,
            _support_threads_tbl.c.status,
            _support_threads_tbl.c.unread_by_admin,
        )
        .where(_support_threads_tbl.c.status.in_(["open", "pending_admin", "waiting_customer"]))
        .order_by(_support_threads_tbl.c.last_message_at.desc())
        .limit(args.limit)
    )
    rows = (await ctx.session.execute(stmt)).mappings().all()
    return {
        "threads": [
            {
                "thread_id": str(r["id"]),
                "customer_name": r["customer_name"],
                "subject": r["subject"],
                "status": r["status"],
                "unread_by_admin": int(r["unread_by_admin"] or 0),
            }
            for r in rows
        ]
    }


async def _tool_customer_lookup(
    ctx: AdminToolContext,
    args: CustomerLookupArgs,
) -> dict[str, Any]:
    pattern = f"%{args.query.strip()}%"
    stmt = (
        select(
            _users_tbl.c.id,
            _users_tbl.c.email,
            _users_tbl.c.full_name,
            _users_tbl.c.phone,
            _users_tbl.c.status,
        )
        .where(
            or_(
                _users_tbl.c.email.ilike(pattern),
                _users_tbl.c.full_name.ilike(pattern),
                _users_tbl.c.phone.ilike(pattern),
            )
        )
        .limit(args.limit)
    )
    rows = (await ctx.session.execute(stmt)).mappings().all()
    return {
        "customers": [
            {
                "user_id": str(r["id"]),
                "email": r["email"],
                "full_name": r["full_name"],
                "phone": r["phone"],
                "status": r["status"],
            }
            for r in rows
        ]
    }


_AdminToolHandler = Callable[[AdminToolContext, Any], Awaitable[dict[str, Any]]]

async def _tool_profit_summary(
    ctx: AdminToolContext,
    _args: EmptyArgs,
) -> dict[str, Any]:
    from app.modules.reports.service import ReportsService

    report = await ReportsService().get_profit_report(ctx.session)
    return {
        "from_date": str(report.from_date),
        "to_date": str(report.to_date),
        "total_orders": report.total_orders,
        "gross_goods_revenue_display": format_bdt(report.gross_goods_revenue),
        "total_discounts_display": format_bdt(report.total_discounts),
        "net_goods_revenue_display": format_bdt(report.net_goods_revenue),
        "total_cost_display": format_bdt(report.total_cost),
        "gross_profit_display": format_bdt(report.gross_profit),
        "profit_margin_pct": report.profit_margin_pct,
        "units_with_cost": report.units_with_cost,
        "units_missing_cost": report.units_missing_cost,
        "is_cost_complete": report.is_cost_complete,
        "cost_warning": report.cost_warning,
    }


ADMIN_TOOLS: dict[str, tuple[type[BaseModel], _AdminToolHandler]] = {
    "sales_summary": (EmptyArgs, _tool_sales_summary),
    "profit_summary": (EmptyArgs, _tool_profit_summary),
    "list_orders": (ListOrdersArgs, _tool_list_orders),
    "pending_bkash_verifications": (LimitArgs, _tool_pending_bkash_verifications),
    "low_stock_items": (LimitArgs, _tool_low_stock_items),
    "top_products": (LimitArgs, _tool_top_products),
    "open_support_threads": (LimitArgs, _tool_open_support_threads),
    "customer_lookup": (CustomerLookupArgs, _tool_customer_lookup),
}


async def dispatch_admin_tool(
    ctx: AdminToolContext,
    tool_name: str,
    raw_args: dict[str, Any] | None = None,
    *,
    timeout_seconds: float = TOOL_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Enforce server-side RBAC in Python BEFORE every admin tool call."""
    if ctx.calls_used >= ctx.max_calls:
        return {"ok": False, "error": "TOOL_CALL_LIMIT_EXCEEDED"}

    # Strict server-side RBAC check before validating or touching DB.
    try:
        enforce_tool_permission(ctx.user, tool_name)
    except ToolPermissionDeniedError as exc:
        ctx.guardrail_flags.append(f"rbac_denied:{tool_name}")
        return {
            "ok": False,
            "tool": tool_name,
            "error": exc.code,
            "message": exc.message,
        }

    spec = ADMIN_TOOLS.get(tool_name)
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


# Merge operational & catalog/growth tools AFTER AdminToolContext is defined
# to avoid circular imports with ops_tools.py and catalog_tools.py.
from app.modules.chatbot.admin.catalog_tools import (  # noqa: E402
    CATALOG_TOOL_PERMISSIONS,
    CATALOG_TOOLS,
)
from app.modules.chatbot.admin.ops_tools import (  # noqa: E402
    OPS_TOOL_PERMISSIONS,
    OPS_TOOLS,
)
from app.modules.chatbot.guardrails.rbac_guard import (  # noqa: E402
    ADMIN_TOOL_PERMISSIONS,
)

ADMIN_TOOL_PERMISSIONS.update(OPS_TOOL_PERMISSIONS)
ADMIN_TOOL_PERMISSIONS.update(CATALOG_TOOL_PERMISSIONS)
ADMIN_TOOLS.update(OPS_TOOLS)
ADMIN_TOOLS.update(CATALOG_TOOLS)


def describe_admin_tools_for_planner() -> list[dict[str, object]]:
    """Return compact JSON-serializable catalog of all registered admin tools."""
    catalog: list[dict[str, object]] = []
    for name, (schema_cls, _handler) in ADMIN_TOOLS.items():
        schema = schema_cls.model_json_schema()
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        args_summary: dict[str, object] = {}
        for prop_name, prop_meta in properties.items():
            args_summary[prop_name] = {
                "type": prop_meta.get("type") or prop_meta.get("anyOf", "any"),
                "required": prop_name in required,
                **({"default": prop_meta["default"]} if "default" in prop_meta else {}),
            }
        catalog.append(
            {
                "name": name,
                "permission": ADMIN_TOOL_PERMISSIONS.get(name, ""),
                "args": args_summary,
            }
        )
    return catalog
